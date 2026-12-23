// Chọn ngày → chọn giờ → "Tiếp tục" → điền thông tin, giống luồng của Calendly.
(() => {
  const root = document.getElementById('booking');
  const $ = (id) => document.getElementById(id);
  const { today, last, api, token } = root.dataset;
  const duration = Number(root.dataset.duration);
  const names = ['Chủ nhật', 'Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy'];
  const pad = (n) => String(n).padStart(2, '0');
  let month = (root.dataset.start || today).slice(0, 7);
  let slots = {};
  let picked = null;
  let request = 0;

  const local = (day) => { const [y, m, d] = day.split('-').map(Number); return new Date(y, m - 1, d); };
  const label = (day) => { const d = local(day); return `${names[d.getDay()]}, ${d.getDate()} tháng ${d.getMonth() + 1}`; };
  const shift = (value, by) => {
    const [y, m] = value.split('-').map(Number);
    const d = new Date(y, m - 1 + by, 1);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
  };

  async function load(skipEmpty) {
    const id = ++request;
    const [y, m] = month.split('-').map(Number);
    $('month').textContent = `Tháng ${m}, ${y}`;
    $('prev').disabled = month <= today.slice(0, 7);
    $('next').disabled = month >= last.slice(0, 7);
    $('times').hidden = true;
    picked = null;
    slots = {};
    $('note').textContent = 'Đang tải giờ trống…';
    draw();
    try {
      const params = new URLSearchParams({ month });
      if (token) params.set('doi-lich', token);
      const res = await fetch(`${api}?${params}`);
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      if (id !== request) return; // người dùng đã chuyển sang tháng khác
      slots = data.slots;
    } catch (err) {
      if (id === request) $('note').textContent = 'Không tải được giờ trống. Hãy tải lại trang.';
      return;
    }
    if (!Object.keys(slots).length && skipEmpty && !$('next').disabled) {
      month = shift(month, 1);
      return load(true);
    }
    $('note').textContent = Object.keys(slots).length ? '' : 'Tháng này không còn giờ trống.';
    draw();
  }

  function draw() {
    const [y, m] = month.split('-').map(Number);
    const blanks = (new Date(y, m - 1, 1).getDay() + 6) % 7;
    const cells = Array.from({ length: blanks }, () => document.createElement('span'));
    for (let d = 1; d <= new Date(y, m, 0).getDate(); d++) {
      const day = `${month}-${pad(d)}`;
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = d;
      b.disabled = !slots[day];
      b.className = (day === today ? 'today ' : '') + (day === picked ? 'on' : '');
      b.setAttribute('aria-label', label(day) + (slots[day] ? ', còn giờ trống' : ', không có giờ trống'));
      b.setAttribute('aria-pressed', day === picked);
      b.onclick = () => {
        picked = day;
        draw();
        showTimes(day);
        $('days').querySelector('.on').focus();
      };
      cells.push(b);
    }
    $('days').replaceChildren(...cells);
  }

  function showTimes(day) {
    $('times').hidden = false;
    $('times').querySelector('h3').textContent = label(day);
    const list = $('times').querySelector('.time-list');
    list.replaceChildren(...slots[day].map((time) => {
      const row = document.createElement('div');
      const pick = document.createElement('button');
      const next = document.createElement('button');
      row.className = 'time';
      pick.type = next.type = 'button';
      pick.className = 'slot';
      pick.textContent = time;
      next.className = 'go';
      next.textContent = 'Tiếp tục';
      next.hidden = true;
      pick.onclick = () => {
        list.querySelectorAll('.time').forEach((r) => { r.classList.remove('on'); r.lastChild.hidden = true; });
        row.classList.add('on');
        next.hidden = false;
        next.focus();
      };
      next.onclick = () => showForm(`${day}T${time}`);
      row.append(pick, next);
      return row;
    }));
    list.scrollTop = 0;
    if (window.innerWidth < 800) $('times').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function showForm(start) {
    const [day, time] = start.split('T');
    const [h, m] = time.split(':').map(Number);
    const end = h * 60 + m + duration;
    $('start').value = start;
    $('picked').hidden = false;
    $('picked').querySelector('span').textContent =
      `${time} – ${pad(Math.floor(end / 60))}:${pad(end % 60)}, ${label(day)}, ${day.slice(0, 4)}`;
    $('step-pick').hidden = true;
    $('step-form').hidden = false;
    window.scrollTo(0, 0);
    const first = $('step-form').querySelector('input:not([type=hidden])');
    if (first) first.focus();
  }

  $('back').onclick = (e) => {
    if ($('step-form').hidden) return;
    e.preventDefault();
    $('step-form').hidden = true;
    $('step-pick').hidden = false;
    $('picked').hidden = true;
  };
  $('step-form').querySelector('form').onsubmit = (e) => { e.target.querySelector('.btn').disabled = true; };
  // Quay lại bằng nút Back của trình duyệt: bật lại nút gửi và lấy giờ trống mới nhất.
  window.addEventListener('pageshow', (e) => {
    if (e.persisted) { $('step-form').querySelector('.btn').disabled = false; load(false); }
  });
  $('prev').onclick = () => { month = shift(month, -1); load(false); };
  $('next').onclick = () => { month = shift(month, 1); load(false); };

  load(!root.dataset.start);
  if (root.dataset.start) showForm(root.dataset.start);
})();
