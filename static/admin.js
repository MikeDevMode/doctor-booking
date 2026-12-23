document.addEventListener('submit', (e) => {
  const text = e.target.dataset.confirm;
  if (text && !confirm(text)) e.preventDefault();
});

document.querySelectorAll('[data-copy]').forEach((btn) => {
  btn.onclick = async () => {
    const label = btn.querySelector('span') || btn;
    const before = label.textContent;
    try {
      await navigator.clipboard.writeText(btn.dataset.copy);
      label.textContent = 'Đã sao chép';
      setTimeout(() => { label.textContent = before; }, 1500);
    } catch (err) {
      prompt('Sao chép link này:', btn.dataset.copy);
    }
  };
});

// Trình soạn giờ làm việc
const tpl = document.getElementById('interval-tpl');
if (tpl) {
  const weekly = document.getElementById('weekly');
  const dirty = weekly.querySelector('.dirty');
  let changed = false;
  const touch = (el) => { if (weekly.contains(el)) { changed = true; dirty.hidden = false; } };
  const add = (row, start, end) => {
    const node = tpl.content.firstElementChild.cloneNode(true);
    const [s, e] = node.querySelectorAll('select');
    s.name = row.dataset.start;
    e.name = row.dataset.end;
    s.value = start;
    e.value = end;
    const box = row.querySelector('.intervals');
    box.insertBefore(node, box.querySelector('.off'));
  };
  const read = (row) => [...row.querySelectorAll('.interval')]
    .map((i) => [...i.querySelectorAll('select')].map((s) => s.value));
  const addNext = (row) => {
    const current = read(row);
    if (!current.length) return add(row, '08:00', '17:00');
    const start = current[current.length - 1][1];
    const hour = Number(start.slice(0, 2));
    if (hour >= 23) return alert('Không còn chỗ cho khoảng giờ mới trong ngày này.');
    add(row, `${String(hour + 1).padStart(2, '0')}:00`, hour >= 22 ? '23:45' : `${String(hour + 2).padStart(2, '0')}:00`);
  };

  document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-add],[data-remove],[data-copy-day]');
    if (!btn) return;
    const row = btn.closest('.day-row');
    if ('add' in btn.dataset) addNext(row);
    if ('remove' in btn.dataset) btn.closest('.interval').remove();
    if ('copyDay' in btn.dataset) {
      const source = read(row);
      [...weekly.querySelectorAll('.day-row')].slice(0, 5).forEach((r) => {
        if (r === row) return;
        r.querySelectorAll('.interval').forEach((i) => i.remove());
        source.forEach(([s, t]) => add(r, s, t));
      });
    }
    touch(row);
  });
  weekly.addEventListener('change', () => touch(weekly));
  weekly.addEventListener('submit', () => { changed = false; });
  window.addEventListener('beforeunload', (e) => { if (changed) e.preventDefault(); });

  const override = document.getElementById('override');
  const custom = override.querySelector('.day-row');
  override.querySelectorAll('[name=kind]').forEach((radio) => {
    radio.onchange = () => {
      custom.hidden = override.elements.kind.value === 'off';
      if (!custom.hidden && !read(custom).length) add(custom, '08:00', '12:00');
    };
  });
}
