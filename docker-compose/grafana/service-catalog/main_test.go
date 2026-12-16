package main

import (
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestSelectors(t *testing.T) {
	r, e := decode("{cluster=\"example\",container=\"pay\",namespace=\"java\",pod=\"job-1\"}")
	if e != nil || r.Container != "pay" {
		t.Fatal(r, e)
	}
	other := Row{"", "other", "api", "node"}
	for _, tt := range []struct{ q, field, want string }{
		{"{cluster=~\"(^example$)\", namespace in(*)}", "container", "pay"},
		{"{cluster=~\"(^example$)\", namespace in(\"php\",\"java\"), container in(\"api\",\"pay\")}", "pod", "job-1"},
		{"{cluster=~\"(^$)\"}", "namespace", "other"},
	} {
		a, ok := filter([]Row{r, r, other}, tt.q, tt.field)
		if !ok || len(a.Values) != 1 || a.Values[0].Value != tt.want {
			t.Fatal(a)
		}
	}
	if _, ok := filter(nil, "*", "container"); ok {
		t.Fatal("arbitrary query accepted")
	}
}
func TestSharedRefresh(t *testing.T) {
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if calls.Add(1) > 1 {
			w.WriteHeader(503)
			return
		}
		if r.FormValue("query") != "fixed" || r.URL.Path != "/select/logsql/streams" {
			t.Error("unexpected upstream query")
		}
		w.Write([]byte("{\"values\":[{\"value\":\"{container=\\\"current\\\",namespace=\\\"java\\\"}\",\"hits\":3}]}"))
	}))
	defer srv.Close()
	c := catalog{recent: "1d", window: "180d", scope: "fixed", upstream: srv.URL, state: filepath.Join(t.TempDir(), "catalog.json"), data: Snapshot{time.Now(), []Row{{"", "java", "quiet", ""}}}}
	var wg sync.WaitGroup
	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func() { defer wg.Done(); c.update() }()
	}
	wg.Wait()
	if calls.Load() != 1 || len(c.data.Rows) != 2 {
		t.Fatal("missing service or duplicate upstream call")
	}
	c.next = time.Time{}
	c.update()
	if len(c.data.Rows) != 2 || calls.Load() != 2 {
		t.Fatal("lost snapshot after failure")
	}
}
func TestFullRefreshAndScopeIsolation(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.FormValue("start") != "30d" {
			t.Error("wrong retention")
		}
		w.Write([]byte("{\"values\":[{\"value\":\"{cluster=\\\"example\\\",namespace=\\\"java\\\",container=\\\"backfilled\\\"}\",\"hits\":2}]}"))
	}))
	defer srv.Close()
	c := catalog{scope: "fixed", upstream: srv.URL, state: filepath.Join(t.TempDir(), "catalog.json"), window: "30d", recent: "30d"}
	if err := c.rebuild(); err != nil {
		t.Fatal(err)
	}
	c.data.Rows = []Row{{"example", "java", "expired", ""}}
	req := httptest.NewRequest("GET", "/select/logsql/field_values?field=container&query=%7Bcluster%3D~%22%28%5Eexample%24%29%22%2C%20namespace%20in%28%2A%29%7D%20%23vvg-123", nil)
	w := httptest.NewRecorder()
	c.ServeHTTP(w, req)
	if w.Code != 200 || len(c.data.Rows) != 1 || c.data.Rows[0].Container != "backfilled" {
		t.Fatal(w.Code, w.Body.String())
	}
	c.data = Snapshot{}
	c.restore()
	if len(c.data.Rows) != 1 {
		t.Fatal("cannot restore cache")
	}
	c.scope = "different"
	c.data = Snapshot{}
	c.restore()
	if len(c.data.Rows) != 0 {
		t.Fatal("cache crossed scope")
	}
}
func TestRetention(t *testing.T) {
	for _, s := range []string{"0", "-1", "30d", "4000"} {
		if _, err := retention(s); err == nil {
			t.Fatal(s)
		}
	}
	if d, _ := retention(""); d != "180d" {
		t.Fatal(d)
	}
	if d, _ := retention("30"); d != "30d" {
		t.Fatal(d)
	}
}
