// Grafana variable-only metadata reader. No request expression is sent upstream.
package main

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

const capRows = 25000

type Row struct{ Cluster, Namespace, Container, Pod string }
type Snapshot struct {
	At   time.Time
	Rows []Row
}
type value struct {
	Value string `json:"value"`
	Hits  int    `json:"hits"`
}
type result struct {
	Values []value `json:"values"`
}
type catalog struct {
	sync.RWMutex
	data                                   Snapshot
	upstream, state, scope, window, recent string
	fresh                                  sync.Mutex
	next                                   time.Time
}

var pair = regexp.MustCompile(`(?:^|,)([a-zA-Z_][a-zA-Z_0-9]*)=("(?:[^"\\]|\\.)*")`)

func decode(s string) (Row, error) {
	var r Row
	if len(s) < 2 || s[0] != '{' || s[len(s)-1] != '}' {
		return r, fmt.Errorf("invalid stream")
	}
	for _, m := range pair.FindAllStringSubmatch(s[1:len(s)-1], -1) {
		v, err := strconv.Unquote(m[2])
		if err != nil {
			return r, err
		}
		switch m[1] {
		case "cluster":
			r.Cluster = v
		case "namespace":
			r.Namespace = v
		case "container":
			r.Container = v
		case "pod":
			r.Pod = v
		}
	}
	return r, nil
}

func (c *catalog) read(window string, timeout time.Duration) ([]Row, error) {
	form := url.Values{"query": {c.scope}, "limit": {strconv.Itoa(capRows)}, "start": {window}, "timeout": {timeout.String()}}
	client := http.Client{Timeout: timeout + time.Second}
	resp, err := client.PostForm(c.upstream+"/select/logsql/streams", form)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return nil, fmt.Errorf("upstream status %d", resp.StatusCode)
	}
	var data result
	if err = json.NewDecoder(io.LimitReader(resp.Body, 16<<20)).Decode(&data); err != nil {
		return nil, err
	}
	if len(data.Values) == 0 || len(data.Values) >= capRows {
		return nil, fmt.Errorf("empty or capped streams: %d", len(data.Values))
	}
	set := map[Row]bool{}
	for _, x := range data.Values {
		r, e := decode(x.Value)
		if e != nil {
			return nil, e
		}
		if r.Namespace != "" && r.Container != "" {
			set[r] = true
		}
	}
	if len(set) == 0 {
		return nil, fmt.Errorf("missing stream labels")
	}
	rows := make([]Row, 0, len(set))
	for r := range set {
		rows = append(rows, r)
	}
	return rows, nil
}

// Full scans run outside the request path. Merge new arrivals during a rebuild.
func (c *catalog) rebuild() error {
	start := time.Now()
	rows, err := c.read(c.window, 19*time.Second)
	if err != nil {
		return err
	}
	c.fresh.Lock()
	defer c.fresh.Unlock()
	if c.recent == c.window && c.data.At.After(start) {
		return nil
	}
	var delta []Row
	if c.recent != c.window {
		delta, err = c.read(c.recent, 2*time.Second)
		if err != nil {
			return err
		}
	}
	next := Snapshot{start, union(rows, delta)}
	if len(next.Rows) > capRows {
		return fmt.Errorf("merged row limit")
	}
	if err = c.save(next); err != nil {
		return err
	}
	c.Lock()
	c.data = next
	c.Unlock()
	log.Printf("snapshot rows=%d duration=%s", len(next.Rows), time.Since(start))
	return nil
}
func union(old, recent []Row) []Row {
	seen := make(map[Row]bool, len(old))
	for _, r := range old {
		seen[r] = true
	}
	for _, r := range recent {
		if !seen[r] {
			old = append(old, r)
			seen[r] = true
		}
	}
	return old
}

type savedSnapshot struct {
	Snapshot
	Source string
}

func (c *catalog) identity() string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(c.upstream+"\x00"+c.scope+"\x00"+c.window)))
}

func (c *catalog) restore() {
	buf, err := os.ReadFile(c.state)
	if err != nil {
		return
	}
	var last savedSnapshot
	if json.Unmarshal(buf, &last) == nil && last.Source == c.identity() && len(last.Rows) > 0 && len(last.Rows) <= capRows && !last.At.IsZero() {
		c.data = last.Snapshot
	}
}
func (c *catalog) save(s Snapshot) error {
	buf, e := json.Marshal(savedSnapshot{s, c.identity()})
	if e != nil {
		return e
	}
	if e = os.WriteFile(c.state+".new", buf, 0600); e != nil {
		return e
	}
	return os.Rename(c.state+".new", c.state)
}
func (c *catalog) update() {
	c.fresh.Lock()
	defer c.fresh.Unlock()
	if time.Now().Before(c.next) {
		return
	}
	rows, e := c.read(c.recent, 1500*time.Millisecond)
	c.next = time.Now().Add(2 * time.Second)
	if e != nil {
		log.Printf("keep previous snapshot: %v", e)
		c.next = time.Now().Add(15 * time.Second)
		return
	}
	c.Lock()
	defer c.Unlock()
	if c.data.At.IsZero() {
		return
	}
	if c.recent == c.window {
		next := Snapshot{time.Now(), rows}
		if e = c.save(next); e != nil {
			log.Print(e)
		}
		c.data = next
		return
	}
	old := len(c.data.Rows)
	joined := union(c.data.Rows, rows)
	if len(joined) > capRows {
		log.Print("row limit")
		return
	}
	if len(joined) > old {
		c.data.Rows = joined
		if e = c.save(c.data); e != nil {
			log.Print(e)
		}
	}
}

var selector = regexp.MustCompile(`^\{cluster=~"\(?\^([a-zA-Z0-9_.-]*)\$\)?\"(?:,\s*namespace in\(([^()]*)\))?(?:,\s*container in\(([^()]*)\))?\}$`)

func allowed(list, item string) bool {
	if list == "" || list == "*" {
		return true
	}
	for _, v := range strings.Split(list, ",") {
		if strings.Trim(strings.TrimSpace(v), "\"") == item {
			return true
		}
	}
	return false
}
func filter(rows []Row, q, field string) (result, bool) {
	m := selector.FindStringSubmatch(q)
	res := result{Values: []value{}}
	if m == nil || !(field == "namespace" || field == "container" || field == "pod") {
		return res, false
	}
	seen := map[string]bool{}
	for _, s := range rows {
		if s.Cluster != m[1] || !allowed(m[2], s.Namespace) || !allowed(m[3], s.Container) {
			continue
		}
		v := s.Namespace
		if field == "container" {
			v = s.Container
		}
		if field == "pod" {
			v = s.Pod
		}
		if v != "" && !seen[v] {
			res.Values = append(res.Values, value{v, 1})
			seen[v] = true
		}
	}
	sort.Slice(res.Values, func(i, j int) bool { return res.Values[i].Value < res.Values[j].Value })
	return res, true
}

func (c *catalog) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	if r.URL.Path == "/health" {
		c.RLock()
		defer c.RUnlock()
		if c.data.At.IsZero() {
			w.WriteHeader(503)
		}
		json.NewEncoder(w).Encode(map[string]any{"window": c.window, "refreshWindow": c.recent, "snapshot": c.data.At, "rows": len(c.data.Rows)})
		return
	}
	if r.URL.Path != "/select/logsql/field_values" || (r.Method != "GET" && r.Method != "POST") {
		http.NotFound(w, r)
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, 65536)
	if err := r.ParseForm(); err != nil {
		http.Error(w, "invalid request", 400)
		return
	}
	q, field := r.Form.Get("query"), r.Form.Get("field")
	q, _, _ = strings.Cut(q, " #vvg-")
	if _, ok := filter(nil, q, field); !ok {
		http.Error(w, "unsupported variable filter", 400)
		return
	}
	c.update()
	c.RLock()
	snap := c.data
	c.RUnlock()
	if snap.At.IsZero() {
		http.Error(w, "catalog warming up", 503)
		return
	}
	res, _ := filter(snap.Rows, q, field)
	json.NewEncoder(w).Encode(res)
}
func retention(s string) (string, error) {
	if s == "" {
		return "180d", nil
	}
	days, err := strconv.Atoi(s)
	if err != nil || days < 1 || days > 3650 {
		return "", fmt.Errorf("VL_RETENTION_DAYS must be between 1 and 3650")
	}
	return strconv.Itoa(days) + "d", nil
}
func main() {
	window, err := retention(os.Getenv("VL_RETENTION_DAYS"))
	if err != nil {
		log.Fatal(err)
	}

	recent := "1d"
	mode := os.Getenv("VL_REFRESH_FULL")
	if mode != "" && mode != "false" && mode != "true" {
		log.Fatal("invalid VL_REFRESH_FULL")
	}
	if mode == "true" {
		recent = window
	}
	c := catalog{window: window, recent: recent, upstream: strings.TrimRight(os.Getenv("VL_URL"), "/"), state: "/cache/catalog.json", scope: os.Getenv("VL_SCOPE")}
	if c.upstream == "" || c.scope == "" {
		log.Fatal("missing VL_URL or VL_SCOPE")
	}
	c.restore()
	reload := make(chan os.Signal, 1)
	signal.Notify(reload, syscall.SIGHUP)
	go func() {
		for {
			interval := 6 * time.Hour
			if err := c.rebuild(); err != nil {
				log.Printf("rebuild failed, using last good snapshot: %v", err)
				interval = 5 * time.Minute
			}
			timer := time.NewTimer(interval)
			select {
			case <-timer.C:
			case <-reload:
				timer.Stop()
			}
		}
	}()
	srv := &http.Server{Addr: ":9429", Handler: &c, ReadTimeout: 5 * time.Second, WriteTimeout: 6 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 16384}
	log.Fatal(srv.ListenAndServe())
}
