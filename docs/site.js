'use strict';

const $ = selector => document.querySelector(selector);
const en = new URLSearchParams(location.search).get('lang') === 'en';
const local = (zh, english) => en ? english : zh;
const repo = 'https://github.com/seaworld008/vvg-logs-system/blob/main/';
const language = $('#language');
if (en) {
  document.documentElement.lang = 'en';
  document.title = 'VVG · Log collection, search, analytics and alerting';
  $('meta[name="description"]').content = 'Explore an open source log pipeline for hosts and Kubernetes. Try a simulated investigation and get deployment guides, dashboards and alerts.';
  for (const element of document.querySelectorAll('[data-en]')) element.textContent = element.dataset.en;
  for (const link of document.querySelectorAll('[data-href]')) link.href = link.dataset.href;
  for (const element of document.querySelectorAll('[data-label]')) element.setAttribute('aria-label', element.dataset.label);
  language.hreflang = 'zh-Hans';
  $('#language span').textContent = '简体中文';
}
function keepSection() {
  language.href = (en ? './' : '?lang=en') + location.hash;
}
keepSection();
window.addEventListener('hashchange', keepSection);

// Each column is a fixed 20-second example. No telemetry or user logs are requested.
const totals = [
  38, 48, 46, 58, 40, 51, 61, 57, 66, 81, 72, 53, 44, 37, 48,
  59, 49, 62, 78, 70, 65, 52, 61, 81, 94, 77, 86, 114, 142, 121,
  89, 63, 68, 79, 62, 57, 49, 41, 55, 62, 71, 59, 51, 46, 53
];
const buckets = totals.map((count, i) => {
  const error = [5, 13, 28, 42, 32, 14, 6][i - 25] ?? [0, 1, 2, 0, 3, 4, 0][i % 7];
  const warn = Math.floor(count * (i % 4 === 1 ? .19 : .12));
  return { count, error, warn, info: count - warn - error };
});
function time(seconds) {
  const two = n => String(n).padStart(2, '0');
  return '14:' + two(Math.floor(seconds / 60)) + ':' + two(seconds % 60);
}

const range = $('#bucket');
const chart = $('#bars-demo');
const pin = $('#pin');
const bars = buckets.map(bucket => {
  const bar = document.createElement('div');
  for (const level of ['error', 'warn', 'info']) {
    const segment = document.createElement('i');
    segment.className = level;
    segment.style.height = (bucket[level] / 150 * 100) + '%';
    bar.append(segment);
  }
  chart.append(bar);
  return bar;
});

function showEvents() {
  const index = range.valueAsNumber;
  const { error, count } = buckets[index];
  const start = index * 20;
  const label = local(count + ' 条命中', count + ' hits');
  const interval = time(start) + ' – ' + time(start + 20);
  const summary = interval + ' · ' + label;
  bars.forEach((bar, i) => bar.classList.toggle('selected', i === index));
  pin.textContent = error + ' ERROR';
  pin.style.left = 100 * (index + .5) / buckets.length + '%';
  pin.classList.toggle('right', index < 15);
  pin.classList.toggle('quiet', error === 0);
  $('#summary').textContent = summary;
  range.setAttribute('aria-valuetext', summary + ' · ' + pin.textContent);
  const rows = [
    error ? ['ERROR', 'POST /checkout · timeout'] : ['INFO', 'POST /checkout · 200 OK'],
    ['WARN', error > 10 ? 'payments · retry scheduled' : 'cache miss · loading cart'],
    ['INFO', 'cart fetched · ' + (12 + index % 9) + ' ms']
  ];
  $('#logs').replaceChildren(...rows.map(([level, message], i) => {
    const li = document.createElement('li');
    const stamp = document.createElement('time');
    const badge = document.createElement('b');
    const text = document.createElement('span');
    stamp.textContent = time(start + 17 - i * 6);
    badge.textContent = level;
    badge.className = level.toLowerCase();
    text.textContent = message;
    li.append(stamp, badge, text);
    return li;
  }));
}
range.addEventListener('input', showEvents);
range.max = String(buckets.length - 1);
showEvents();
$('.demo').hidden = false;

const dashboards = {
  access: [
    local('Gateway 请求量、延迟分布与慢接口排行，使用合成流量', 'Gateway latency and endpoint rankings with synthetic traffic'),
    local('合成流量示例。44,173 次调用，平均耗时 180 ms，P99 达到 1,503 ms。', 'Synthetic traffic. The 44,173 calls averaged 180 ms, yet P99 reached 1,503 ms.')],
  search: [
    local('Grafana 日志级别、筛选条件与命中趋势', 'Grafana log filters and hits by severity'),
    local('从最近 15 分钟开始。按服务和级别筛选，明细默认最多展示 500 行，总量另查统计。', 'Start with 15 minutes. Filter by service and level. Use counts for totals beyond the default 500 detail rows.')],
  nginx: [
    local('多项目 NGINX 访问分析，使用合成流量', 'Multi-project NGINX analytics with synthetic traffic'),
    local('合成流量示例。按项目、站点和域名筛选，对照接口调用量和错误分布。', 'Synthetic traffic. Compare request volume and errors by project, site and domain.')],
  vl: [
    local('VictoriaLogs 写入、容量与资源指标', 'VictoriaLogs ingestion, storage and resources'),
    local('日志量突然下降时，先核对写入、丢弃和存储空间，再检查查询是否排队。', 'When volume drops, compare ingestion, drops and free space before checking query queues.')],
  mq: [
    local('AutoMQ Broker 状态与消息流量监控', 'AutoMQ broker health and message traffic'),
    local('同时观察 Broker、生产与消费进度。恢复发送后，还要确认积压持续下降。', 'Check the broker, producers and consumers together. After delivery resumes, verify the backlog is shrinking.')]
};
const dialog = $('dialog');
function showDashboard(button) {
  const [alt, copy] = dashboards[button.dataset.shot];
  const path = button.dataset.image;
  $('#shot').alt = alt;
  $('#shot').src = path;
  $('#zoom').href = path;
  $('#guide').href = repo + button.dataset.doc;
  $('#caption').textContent = copy;
}
if (typeof dialog.showModal === 'function') {
  $('#zoom').addEventListener('click', event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    $('#large').src = $('#shot').src;
    $('#large').alt = $('#shot').alt;
    $('#large-label').textContent = $('#shot').alt;
    $('#original').href = $('#shot').src;
    dialog.showModal();
  });
  $('#dismiss').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', event => {
    if (event.target === dialog) dialog.close();
  });
}

const routes = {
  direct: [['Vector', 'VictoriaLogs', 'Grafana'],
    local('先接入一台主机或一个 Kubernetes 节点。每份文件只由一个采集器读取，检查异常堆栈是否完整，以及文件轮转后能否继续查到新日志。',
      'Start with one host or Kubernetes node. Assign one reader per file, inspect a complete stack trace and check for new messages after rotation.')],
  replay: [['Vector', 'AutoMQ', 'Vector consumer', 'VictoriaLogs'],
    local('后端维护超过本地缓冲窗口时，可用 AutoMQ 和对象存储延长重放时间。按项目隔离消费组，恢复后对账并检查重复。单节点示例不提供集群高可用。',
      'When downtime outlasts local buffering, use AutoMQ and object storage for replay. Isolate consumer groups and reconcile duplicates. The single-broker example has no cluster redundancy.')],
  analytics: [['Vector', 'ClickHouse', 'Grafana'],
    local('分析分支只输出白名单字段，在 ClickHouse 中查询明细和分时汇总。排障原文另行遮蔽凭据后送往 VictoriaLogs。上线前必须核验实际格式和失败路径。',
      'Send allowlisted fields to ClickHouse for detail and rollup queries. Send masked diagnostics separately to VictoriaLogs. Test real input formats and failure paths first.')],
  alerts: [['vmagent', 'VictoriaMetrics', local('夜莺', 'Nightingale')],
    local('采集组件指标，按目的端监控远写。示例规则在单队列待发数据超过 64 MiB 且持续 10 分钟后告警。导入规则时按实际负载调整，再用合成样本验证触发和恢复。',
      'Monitor remote writes per destination. One example rule fires after 10 minutes above 64 MiB pending in one queue. Import and tune rules, then test firing and recovery with synthetic samples.')]
};
function showRoute(button) {
  const [nodes, copy] = routes[button.dataset.route];
  $('#flow').replaceChildren(...nodes.map(text => {
    const li = document.createElement('li');
    li.textContent = text;
    return li;
  }));
  $('#explain').textContent = copy;
  $('#route-link').href = repo + button.dataset.doc;
}
function choices(selector, render) {
  const group = $(selector);
  const buttons = [...group.querySelectorAll('button')];
  for (const item of buttons) {
    item.addEventListener('click', () => {
      for (const other of buttons) other.setAttribute('aria-pressed', String(other === item));
      render(item);
    });
  }
  render(buttons[0]);
  group.hidden = false;
}
choices('.tabs', showDashboard);
choices('.choices', showRoute);

const copy = $('#copy-btn');
const copyLabel = $('#copy-btn span');
const originalLabel = copyLabel.textContent;
let resetLabel;
copy.hidden = false;
copy.addEventListener('click', async () => {
  clearTimeout(resetLabel);
  const commands = $('#commands');
  try {
    await navigator.clipboard.writeText(commands.textContent);
    copyLabel.textContent = local('已复制', 'Copied');
  } catch {
    const selection = document.createRange();
    selection.selectNodeContents(commands);
    window.getSelection().removeAllRanges();
    window.getSelection().addRange(selection);
    copyLabel.textContent = local('已选中，请手动复制', 'Selected · Copy manually');
  }
  resetLabel = setTimeout(() => { copyLabel.textContent = originalLabel; }, 3000);
});

// Static contour lines sit behind the demo, never obscuring content or moving on scroll.
const canvas = $('#streams');
function drawStreams() {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const scale = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = w * scale;
  canvas.height = h * scale;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.scale(scale, scale);
  const colors = ctx.createLinearGradient(0, 0, w, 0);
  colors.addColorStop(0, '#24d9c6');
  colors.addColorStop(.48, '#19928c');
  colors.addColorStop(.82, '#3d80e7');
  colors.addColorStop(1, '#64bcff');
  ctx.strokeStyle = ctx.fillStyle = colors;
  for (let j = 0; j < 46; j++) {
    const t = j / 45;
    ctx.beginPath();
    for (let x = -4; x < w + 6; x += 4) {
      const u = x / w;
      const y = h * (.76 + t * .18 - u * .46 + .17 * Math.sin(7.5 * u - .6 + t * .97) + .075 * Math.cos(14 * u + 1.3 + 2 * t));
      ctx.lineTo(x, y);
      if ((j * 67 + x) % 283 === 0) {
        ctx.globalAlpha = .6;
        ctx.fillRect(x - 1.4, y - 1.4, 2.8, 2.8);
      }
    }
    ctx.lineWidth = .8;
    ctx.globalAlpha = .06 + Math.pow(Math.sin(j * .2), 4) * .26;
    ctx.stroke();
  }
}
let nextFrame;
if ('ResizeObserver' in window) {
  new ResizeObserver(() => {
    cancelAnimationFrame(nextFrame);
    nextFrame = requestAnimationFrame(drawStreams);
  }).observe(canvas);
} else {
  drawStreams();
}
