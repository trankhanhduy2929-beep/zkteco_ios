const state = { employees: [], attendance: [], attendancePage: 1, attendanceTotal: 0, attendanceView: 'grouped', employeeTimesheet: [], selectedEmployeeId: null, timePresets: [], temporaryTime: {active:false}, temporaryTimePolling: false, temporaryTimeInitialized: false, temporaryClockOffset: null, device: null, confirmAction: null, liveAttendanceId: null, livePolling: false, liveAbortController: null, livePollTimer: null, deviceClock: null, deviceClockFetchedAt: 0 };
const APP_BASE = document.querySelector('base')?.href || `${location.origin}/`;
const appUrl = path => new URL(String(path).replace(/^\//, ''), APP_BASE).toString();

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const esc = (value = '') => String(value).replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const parseAppDate = value => {
  const text = String(value || '');
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) {
    const [year, month, day] = text.split('-').map(Number);
    return new Date(year, month - 1, day);
  }
  return new Date(text.replace(' ', 'T'));
};
const fmtDate = value => value ? new Intl.DateTimeFormat('vi-VN', {day:'2-digit', month:'2-digit', year:'numeric'}).format(parseAppDate(value)) : '—';
const fmtTime = value => value ? new Intl.DateTimeFormat('vi-VN', {hour:'2-digit', minute:'2-digit', second:'2-digit'}).format(parseAppDate(value)) : '—';
const fmtDateTime = value => value ? `${fmtTime(value)} · ${fmtDate(value)}` : '—';
const fmtDuration = value => {
  const total = Math.max(0, Math.round(Number(value) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  return hours ? `${hours}g ${String(minutes).padStart(2, '0')}p` : `${minutes}p`;
};
const workTimeCell = item => item.total_punches ? `<div class="work-time"><strong>~${esc(fmtDuration(item.work_seconds))}</strong>${item.break_seconds ? `<small>Nghỉ ${esc(fmtDuration(item.break_seconds))}</small>` : ''}</div>` : '<span class="no-time">—</span>';
const initials = name => (name || '?').trim().split(/\s+/).slice(-2).map(x => x[0]).join('').toUpperCase();
const toLocalDateTimeInput = (value = new Date()) => {
  const date = value instanceof Date ? value : new Date(String(value).replace(' ', 'T'));
  const pad = number => String(number).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth()+1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
};
const currentMonth = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}`;
};
const monthBounds = month => {
  const [year, monthNumber] = month.split('-').map(Number);
  const lastDay = new Date(year, monthNumber, 0).getDate();
  return {start:`${month}-01`, end:`${month}-${String(lastDay).padStart(2,'0')}`};
};

function setDeviceClock(value) {
  state.deviceClock = value ? new Date(String(value).replace(' ', 'T')) : null;
  state.deviceClockFetchedAt = Date.now();
  if (state.device && value) state.device.time = value;
  renderDeviceClock();
}

function renderDeviceClock() {
  if (!state.deviceClock) return;
  const value = new Date(state.deviceClock.getTime() + (Date.now() - state.deviceClockFetchedAt));
  const pad = number => String(number).padStart(2, '0');
  const time = `${pad(value.getHours())}:${pad(value.getMinutes())}:${pad(value.getSeconds())}`;
  const date = `${pad(value.getDate())}/${pad(value.getMonth()+1)}/${value.getFullYear()}`;
  $('#overview-device-time').textContent = `${time} · ${date}`;
  $('#summary-time').textContent = time;
  const presetClock = $('#time-preset-device-time');
  if (presetClock) presetClock.textContent = `${time} · ${date}`;
}

async function api(url, options = {}) {
  const isFormData = options.body instanceof FormData;
  const init = { ...options, cache:'no-store', headers: { ...(options.body && !isFormData ? {'Content-Type':'application/json'} : {}), ...(options.headers || {}) } };
  const response = await fetch(appUrl(url), init);
  if (response.status === 401) { location.reload(); throw new Error('Phiên đăng nhập đã hết hạn'); }
  if (!response.ok) {
    let message = `Lỗi ${response.status}`;
    try { const body = await response.json(); message = body.detail || message; } catch (_) {}
    throw new Error(Array.isArray(message) ? message.map(x => x.msg).join(', ') : message);
  }
  if (response.status === 204) return null;
  return response.json();
}

function toast(message, type = 'success') {
  const item = document.createElement('div');
  item.className = `toast ${type}`;
  item.textContent = message;
  $('#toast-stack').append(item);
  setTimeout(() => item.remove(), 3600);
}

function setBusy(button, busy, label = 'Đang xử lý…') {
  if (!button) return;
  if (busy) { button.dataset.oldHtml = button.innerHTML; button.innerHTML = label; button.disabled = true; }
  else { button.innerHTML = button.dataset.oldHtml || button.innerHTML; button.disabled = false; }
}

const titles = {
  dashboard: ['TRUNG TÂM ĐIỀU KHIỂN', 'Tổng quan'], employees: ['QUẢN LÝ NHÂN SỰ', 'Nhân viên'],
  attendance: ['DỮ LIỆU RA VÀO', 'Chấm công'], 'time-presets': ['ĐIỀU KHIỂN THỜI GIAN', 'Đặt giờ thủ công'],
  device: ['CẤU HÌNH & ĐIỀU KHIỂN', 'Thiết bị'], audit: ['AN TOÀN DỮ LIỆU', 'Kiểm toán']
};

function navigate(page) {
  $$('.page').forEach(x => x.classList.toggle('active', x.id === `page-${page}`));
  $$('.nav-item[data-page]').forEach(x => x.classList.toggle('active', x.dataset.page === page));
  $('#page-eyebrow').textContent = titles[page][0]; $('#page-title').textContent = titles[page][1];
  $('#sidebar').classList.remove('open');
  if (page === 'employees') loadEmployees();
  if (page === 'attendance') loadAttendance();
  if (page === 'time-presets') Promise.all([loadTimePresets(), loadTemporaryTimeStatus(true)]);
  if (page === 'device') loadDevice();
  if (page === 'audit') loadAudit();
}

async function loadDashboard() {
  try {
    const data = await api('/api/dashboard');
    $('#stat-employees').textContent = data.employees; $('#stat-punches').textContent = data.punches_today;
    $('#stat-corrections').textContent = data.corrections; $('#stat-sync').textContent = data.last_sync ? fmtDateTime(data.last_sync) : 'Chưa có';
    $('#recent-list').innerHTML = data.recent.length ? data.recent.map(item => `
      <div class="activity-item"><div class="activity-avatar">${esc(initials(item.name || item.user_id))}</div>
      <div><strong>${esc(item.name || `Nhân viên ${item.user_id}`)}</strong><span>Mã NV ${esc(item.user_id)}${item.corrected ? ' · Đã điều chỉnh' : ''}</span></div>
      <div class="activity-time"><strong>${esc(fmtTime(item.effective_time))}</strong><span>${esc(fmtDate(item.effective_time))}</span></div></div>`).join('') : '<div class="empty">Chưa có dữ liệu. Hãy đồng bộ với thiết bị.</div>';
  } catch (error) { toast(error.message, 'error'); }
}

function showDeviceStatus(data) {
  state.device = data;
  $('#side-status').textContent = 'Đang kết nối'; $('#side-status-dot').classList.remove('offline');
  ['#device-badge','#device-status-badge'].forEach(id => { $(id).textContent = 'Trực tuyến'; $(id).className = 'badge success'; });
  $('#summary-platform').textContent = data.platform || 'ZKTeco'; setDeviceClock(data.time);
  $('#device-platform').textContent = data.platform || 'ZKTeco'; $('#device-serial').textContent = `Serial: ${data.serial_number || '—'}`;
  $('#device-firmware').textContent = data.firmware || '—';
  $('#device-platform-detail').textContent = data.platform || '—'; $('#device-mac').textContent = data.mac || '—';
  $('#device-name').textContent = data.device_name || '(không đặt tên)';
}

function showDeviceOffline(message = 'Không kết nối') {
  $('#side-status').textContent = 'Ngoại tuyến'; $('#side-status-dot').classList.add('offline');
  ['#device-badge','#device-status-badge'].forEach(id => { $(id).textContent = 'Ngoại tuyến'; $(id).className = 'badge warn'; });
  $('#overview-device-time').textContent = 'Không kết nối được thiết bị';
  const presetClock = $('#time-preset-device-time');
  if (presetClock) presetClock.textContent = 'Không kết nối';
  if (message) console.info(message);
}

async function loadDevice(silent = false) {
  try { showDeviceStatus(await api('/api/device/status')); }
  catch (error) { showDeviceOffline(error.message); if (!silent) toast(error.message, 'error'); }
}

async function refreshDeviceClock() {
  try {
    const data = await api('/api/device/time');
    setDeviceClock(data.value);
    $('#side-status').textContent = 'Đang kết nối'; $('#side-status-dot').classList.remove('offline');
    ['#device-badge','#device-status-badge'].forEach(id => { $(id).textContent = 'Trực tuyến'; $(id).className = 'badge success'; });
  } catch (error) {
    state.deviceClock = null;
    showDeviceOffline(error.message);
  }
}

async function sync(button = $('#sync-btn')) {
  setBusy(button, true, '↻ Đang đồng bộ…');
  try {
    const result = await api('/api/sync', {method:'POST'});
    toast(`Đã đồng bộ ${result.users} nhân viên, thêm ${result.inserted} lượt chấm`);
    await Promise.all([loadDashboard(), loadDevice(true)]);
    if ($('#page-employees').classList.contains('active')) loadEmployees();
    if ($('#page-attendance').classList.contains('active')) loadAttendance();
  } catch (error) { toast(error.message, 'error'); showDeviceOffline(); }
  finally { setBusy(button, false); }
}

async function loadEmployees() {
  try {
    const q = encodeURIComponent($('#employee-search').value.trim());
    state.employees = await api(`/api/employees?q=${q}`);
    $('#employee-count').textContent = `${state.employees.length} nhân viên`;
    $('#employee-table').innerHTML = state.employees.length ? state.employees.map(employee => `
      <tr><td><div class="employee-cell"><div class="employee-avatar">${esc(initials(employee.name || employee.user_id))}</div><div><strong>${esc(employee.name || 'Chưa đặt tên')}</strong><small>Đồng bộ ${esc(fmtDateTime(employee.synced_at))}</small></div></div></td>
      <td><strong>${esc(employee.user_id)}</strong></td><td>${employee.device_uid}</td><td><span class="badge ${employee.privilege === 14 ? 'info':'neutral'}">${employee.privilege === 14 ? 'Quản trị':'Nhân viên'}</span></td><td>${employee.card || '—'}</td>
      <td><div class="action-group"><button class="table-action view-employee-timesheet" data-id="${employee.id}" title="Xem bảng công tháng">◷</button></div></td></tr>`).join('') : '<tr><td colspan="6"><div class="empty">Không tìm thấy nhân viên.</div></td></tr>';
  } catch (error) { toast(error.message, 'error'); }
}

function openModal(id) {
  const modal = $(id);
  if (!modal) return;
  modal.classList.remove('hidden');
  document.body.classList.add('modal-open');
}
function closeModals() {
  $$('.modal-backdrop').forEach(x => x.classList.add('hidden'));
  document.body.classList.remove('modal-open');
  state.confirmAction = null;
}

function askConfirm({title, message, expected = '', button = 'Xác nhận', action}) {
  $('#confirm-title').textContent = title; $('#confirm-message').innerHTML = message;
  $('#confirm-input-wrap').classList.toggle('hidden', !expected); $('#confirm-input').value = '';
  $('#confirm-input').placeholder = expected; $('#confirm-submit').textContent = button;
  state.confirmAction = async () => {
    if (expected && $('#confirm-input').value !== expected) { toast('Nội dung xác nhận chưa đúng', 'error'); return; }
    const submit = $('#confirm-submit'); setBusy(submit, true);
    try { await action($('#confirm-input').value); closeModals(); }
    catch (error) { toast(error.message, 'error'); }
    finally { setBusy(submit, false); }
  };
  openModal('#confirm-modal');
}

function attendanceQuery(page = state.attendancePage) {
  const params = new URLSearchParams({page, limit:state.attendanceView === 'grouped' ? 100 : 100});
  const mode = $('#attendance-filter-mode').value;
  if (mode === 'month') {
    const range = monthBounds($('#attendance-month').value || currentMonth());
    params.set('start', range.start); params.set('end', range.end);
  } else if (mode === 'range') {
    if ($('#attendance-start').value) params.set('start', $('#attendance-start').value);
    if ($('#attendance-end').value) params.set('end', $('#attendance-end').value);
  }
  if ($('#attendance-search').value.trim()) params.set('q', $('#attendance-search').value.trim());
  return params;
}

function updateExportFields() {
  const period = $('input[name="export-period"]:checked').value;
  $('#export-day-wrap').classList.toggle('hidden', period !== 'day');
  $('#export-month-wrap').classList.toggle('hidden', period !== 'month');
  $('#export-year-wrap').classList.toggle('hidden', period !== 'year');
}

function openExportMenu() {
  const today = toLocalDateTimeInput().slice(0, 10);
  $('#export-day').value = today;
  $('#export-month').value = today.slice(0, 7);
  $('#export-year').value = today.slice(0, 4);
  updateExportFields();
  openModal('#export-modal');
}

function exportAttendance(event) {
  event.preventDefault();
  const period = $('input[name="export-period"]:checked').value;
  const inputs = {day:'#export-day', month:'#export-month', year:'#export-year'};
  const value = $(inputs[period]).value;
  if (!value) { toast('Hãy chọn thời gian cần xuất', 'error'); return; }
  closeModals();
  location.href = appUrl(`/api/reports/attendance.csv?period=${encodeURIComponent(period)}&value=${encodeURIComponent(value)}`);
}

async function loadAttendance(page = state.attendancePage) {
  try {
    const endpoint = state.attendanceView === 'grouped' ? '/api/timesheet' : '/api/attendance';
    const data = await api(`${endpoint}?${attendanceQuery(page)}`); state.attendance = data.items;
    state.attendancePage = data.page; state.attendanceTotal = data.total;
    $('#attendance-count').textContent = state.attendanceView === 'grouped' ? `${data.total.toLocaleString('vi-VN')} ngày công` : `${data.total.toLocaleString('vi-VN')} lượt chấm`;
    $('#page-info').textContent = `Trang ${data.page} / ${Math.max(1, Math.ceil(data.total/data.limit))}`;
    $('#prev-page').disabled = data.page <= 1; $('#next-page').disabled = data.page * data.limit >= data.total;
    $('#page-attendance .pagination').classList.toggle('hidden', data.total <= data.limit);
    if (state.attendanceView === 'raw') {
      $('#attendance-table-title').textContent = 'Tất cả lượt chấm thô';
      $('#attendance-mode-badge').textContent = 'Mỗi lượt một dòng';
      $('#attendance-head').innerHTML = '<tr><th>Nhân viên</th><th>Ngày</th><th>Giờ chấm</th><th>Loại</th><th>Nguồn</th><th></th></tr>';
      $('#attendance-table').innerHTML = data.items.length ? data.items.map(item => `<tr><td><div class="employee-cell"><div class="employee-avatar">${esc(initials(item.name || item.user_id))}</div><div><strong>${esc(item.name || 'Chưa có tên')}</strong><small>Mã NV ${esc(item.user_id)}</small></div></div></td><td><strong>${esc(fmtDate(item.effective_time))}</strong></td><td><strong>${esc(fmtTime(item.effective_time))}</strong></td><td>${punchLabel(item.effective_punch)}</td><td>${sourceBadge(item.source)}</td><td><button class="table-action edit-punch" data-id="${item.id}" data-kind="Lượt chấm">✎</button></td></tr>`).join('') : '<tr><td colspan="6"><div class="empty">Không có lượt chấm trong phạm vi đã chọn.</div></td></tr>';
      return;
    }
    $('#attendance-table-title').textContent = 'Bảng công vào – ra';
    $('#attendance-mode-badge').textContent = 'Đầy đủ lượt chấm';
    $('#attendance-head').innerHTML = '<tr><th>Nhân viên</th><th>Ngày</th><th>Giờ vào</th><th>Giờ ra</th><th>Tổng giờ</th><th>Số lượt</th></tr>';
    const timeCell = (punch, kind) => punch ? `<div class="time-cell"><strong>${esc(fmtTime(punch.effective_time))}</strong><button class="table-action edit-punch" data-id="${punch.id}" data-kind="${kind}" title="Chỉnh giờ">✎</button></div>` : '<span class="no-time">—</span>';
    const allPunches = item => `<div class="punch-list">${item.punches.map((punch, index) => `<button class="punch-chip edit-punch ${punch.source === 'local_history' ? 'local-history' : ''}" data-id="${punch.id}" data-kind="Lượt chấm ${index + 1}" title="${punch.source === 'local_history' ? 'Dữ liệu cục bộ từ phiên bản cũ · ' : ''}Bấm để chỉnh giờ">${esc(fmtTime(punch.effective_time))}${punch.source === 'local_history' ? ' · Cũ' : ''}</button>`).join('')}</div>`;
    $('#attendance-table').innerHTML = data.items.length ? data.items.map(item => `
      <tr class="attendance-summary-row"><td><div class="employee-cell"><div class="employee-avatar">${esc(initials(item.name || item.user_id))}</div><div><strong>${esc(item.name || 'Chưa có tên')}</strong><small>Mã NV ${esc(item.user_id)}</small></div></div></td>
      <td><strong>${esc(fmtDate(item.work_date))}</strong></td><td>${timeCell(item.check_in, 'Giờ vào')}</td><td>${timeCell(item.check_out, 'Giờ ra')}</td><td>${workTimeCell(item)}</td><td><span class="badge ${item.unpaired_punch ? 'warn' : 'neutral'}">${item.total_punches} mốc giờ${item.unpaired_punch ? ' · 1 lượt lẻ' : ''}</span></td></tr>
      <tr class="punch-detail-row"><td colspan="6"><div class="punch-detail"><span class="punch-detail-label">Tất cả lượt trong ngày</span>${allPunches(item)}</div></td></tr>`).join('') : '<tr><td colspan="6"><div class="empty">Không có dữ liệu trong khoảng đã chọn.</div></td></tr>';
  } catch (error) { toast(error.message, 'error'); }
}

async function loadAttendanceCoverage() {
  try {
    const data = await api('/api/attendance/range');
    $('#attendance-coverage').innerHTML = data.total ? `<span class="status-dot"></span><strong>${data.total.toLocaleString('vi-VN')} lượt</strong><span>Từ ${esc(fmtDate(data.min_time))} đến ${esc(fmtDate(data.max_time))} · ${data.total_days.toLocaleString('vi-VN')} ngày có dữ liệu</span>` : '<span class="status-dot offline"></span><strong>Chưa có dữ liệu — hãy bấm Đồng bộ</strong>';
  } catch (error) { $('#attendance-coverage').innerHTML = `<span class="status-dot offline"></span><strong>${esc(error.message)}</strong>`; }
}

function updateAttendanceFilterUI() {
  const mode = $('#attendance-filter-mode').value;
  $('#month-filter-group').classList.toggle('hidden', mode !== 'month');
  $('#range-filter-group').classList.toggle('hidden', mode !== 'range');
}

function shiftAttendanceMonth(delta) {
  const [year, month] = ($('#attendance-month').value || currentMonth()).split('-').map(Number);
  const target = new Date(year, month - 1 + delta, 1);
  $('#attendance-month').value = `${target.getFullYear()}-${String(target.getMonth()+1).padStart(2,'0')}`;
  loadAttendance(1);
}

function punchLabel(value) {
  const labels = {0:'Vào',1:'Ra',2:'Ra giải lao',3:'Vào giải lao',4:'Vào tăng ca',5:'Ra tăng ca'};
  return `<span class="badge neutral">${esc(labels[value] ?? `Mã ${value}`)}</span>`;
}

function sourceBadge(source) {
  if (source === 'local_history') return '<span class="badge local-history">Dữ liệu cục bộ cũ</span>';
  return '<span class="badge neutral">Máy ZKTeco</span>';
}

function openCorrection(punch, item, kind) {
  $('#correction-attendance-id').value = punch.id;
  $('#correction-context').innerHTML = `<strong>${esc(item.name || `Nhân viên ${item.user_id}`)}</strong><br>${esc(kind)} · ${esc(fmtDate(punch.effective_time))}`;
  $('#corrected-time').value = punch.effective_time.replace(' ', 'T').slice(0,16);
  openModal('#correction-modal');
}

async function saveCorrection(event) {
  event.preventDefault(); const button = $('#correction-form button[type=submit]'); setBusy(button, true);
  const id = $('#correction-attendance-id').value;
  const returnToEmployee = !$('#employee-timesheet-modal').classList.contains('hidden');
  try {
    await api(`/api/attendance/${id}/correction`, {method:'POST', body:JSON.stringify({corrected_time:$('#corrected-time').value, corrected_punch:null})});
    closeModals(); toast('Đã áp dụng giờ điều chỉnh');
    await Promise.all([loadAttendance(), loadDashboard()]);
    if (returnToEmployee && state.selectedEmployeeId) {
      openModal('#employee-timesheet-modal'); await loadEmployeeTimesheet();
    }
  } catch (error) { toast(error.message, 'error'); }
  finally { setBusy(button, false); }
}

async function openEmployeeTimesheet(employee) {
  state.selectedEmployeeId = employee.id;
  $('#employee-timesheet-title').textContent = employee.name || `Nhân viên ${employee.user_id}`;
  $('#employee-timesheet-month').value = $('#attendance-month').value || currentMonth();
  openModal('#employee-timesheet-modal');
  await loadEmployeeTimesheet();
}

async function loadEmployeeTimesheet() {
  if (!state.selectedEmployeeId) return;
  const month = $('#employee-timesheet-month').value || currentMonth();
  const table = $('#employee-timesheet-table');
  table.innerHTML = '<tr><td colspan="5"><div class="empty">Đang tải bảng công tháng…</div></td></tr>';
  try {
    const data = await api(`/api/employees/${state.selectedEmployeeId}/timesheet?month=${encodeURIComponent(month)}`);
    state.employeeTimesheet = data.items;
    $('#employee-timesheet-title').textContent = `${data.employee.name || `Nhân viên ${data.employee.user_id}`} · ${month}`;
    $('#employee-work-days').textContent = `${data.work_days} ngày công`;
    $('#employee-punch-total').textContent = `${data.total_punches} lượt chấm`;
    $('#employee-total-hours').textContent = `${fmtDuration(data.total_work_seconds)} tổng`;
    const timeCell = punch => punch ? `<strong>${esc(fmtTime(punch.effective_time))}</strong>` : '<span class="no-time">—</span>';
    table.innerHTML = data.items.length ? data.items.map(item => `<tr><td><strong>${esc(fmtDate(item.work_date))}</strong></td><td>${timeCell(item.check_in)}</td><td><div class="punch-list">${item.punches.map(punch=>`<span class="punch-chip readonly ${punch.source === 'local_history' ? 'local-history' : ''}">${esc(fmtTime(punch.effective_time))}${punch.source === 'local_history' ? ' · Cũ' : ''}</span>`).join('')}</div></td><td>${timeCell(item.check_out)}</td><td>${workTimeCell(item)}</td></tr>`).join('') : '<tr><td colspan="5"><div class="empty">Nhân viên chưa có lượt chấm trong tháng này.</div></td></tr>';
  } catch (error) { table.innerHTML = `<tr><td colspan="5"><div class="empty">${esc(error.message)}</div></td></tr>`; }
}

function selectedDeviceTimeMode() {
  return $('input[name="device-time-mode"]:checked')?.value || 'temporary';
}

function selectedDeviceTimeDuration() {
  return Math.min(300, Math.max(3, Number($('#device-time-duration')?.value || 10)));
}

function setDeviceTimeFormError(message = '') {
  const error = $('#device-time-form-error');
  error.textContent = message;
  error.classList.toggle('hidden', !message);
}

function updateDeviceTimeDurationButtons() {
  const duration = selectedDeviceTimeDuration();
  $$('[data-device-time-duration]').forEach(button => button.classList.toggle('active', Number(button.dataset.deviceTimeDuration) === duration));
}

function updateDeviceTimeModeUI() {
  const temporary = selectedDeviceTimeMode() === 'temporary';
  const restoreOnPunch = Boolean($('#device-time-restore-on-punch')?.checked);
  $('#device-time-temporary-options').classList.toggle('hidden', !temporary);
  $('#device-time-post-punch-wrap').classList.toggle('hidden', !temporary || !restoreOnPunch);
  $('#device-time-duration').required = temporary;
  $('#device-time-submit').textContent = temporary ? 'Bật giờ tạm' : 'Đặt và giữ giờ';
  $('.dashboard-time-preview')?.classList.toggle('temporary-preview', temporary);
  updateDeviceTimeDurationButtons();
  updateDeviceTimePreview();
}

function openDeviceTime() {
  if (state.device?.time) {
    $('#device-time-date').value = state.device.time.slice(0,10);
    $('#device-time-clock').value = state.device.time.slice(11,19);
  } else {
    setHoChiMinhTimeFields();
  }
  const temporaryMode = $('input[name="device-time-mode"][value="temporary"]');
  if (temporaryMode) temporaryMode.checked = true;
  $('#device-time-duration').value = '10';
  $('#device-time-restore-on-punch').checked = true;
  $('#device-time-post-punch-delay').value = '3';
  setDeviceTimeFormError();
  updateDeviceTimeModeUI();
  openModal('#device-time-modal');
}

function hoChiMinhNowParts() {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
    timeZone:'Asia/Ho_Chi_Minh', year:'numeric', month:'2-digit', day:'2-digit',
    hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23'
  }).formatToParts(new Date()).filter(part => part.type !== 'literal').map(part => [part.type, part.value]));
  return {date:`${parts.year}-${parts.month}-${parts.day}`, time:`${parts.hour}:${parts.minute}:${parts.second}`};
}

function setHoChiMinhTimeFields() {
  const value = hoChiMinhNowParts();
  $('#device-time-date').value = value.date; $('#device-time-clock').value = value.time;
  updateDeviceTimePreview();
}

function updateDeviceTimePreview() {
  const date = $('#device-time-date').value, clock = $('#device-time-clock').value;
  const temporary = selectedDeviceTimeMode() === 'temporary';
  const duration = selectedDeviceTimeDuration();
  $('#device-time-preview').textContent = date && clock ? `${clock} · ${date.split('-').reverse().join('/')}` : '—';
  $('#device-time-preview-mode').textContent = temporary ? `GIỜ TẠM · ${duration} GIÂY` : 'ĐẶT VÀ GIỮ NGUYÊN';
  updateDeviceTimeDurationButtons();
}

function adjustDeviceTime(minutes) {
  const date = $('#device-time-date').value, clock = $('#device-time-clock').value;
  if (!date || !clock) { setHoChiMinhTimeFields(); return; }
  const value = new Date(`${date}T${clock}Z`); value.setUTCMinutes(value.getUTCMinutes() + minutes);
  $('#device-time-date').value = value.toISOString().slice(0,10);
  $('#device-time-clock').value = value.toISOString().slice(11,19);
  updateDeviceTimePreview();
}

async function saveDeviceTime(event) {
  event.preventDefault();
  const button = $('#device-time-submit');
  const date = $('#device-time-date').value;
  const clock = $('#device-time-clock').value;
  const temporary = selectedDeviceTimeMode() === 'temporary';
  const restoreAfterSeconds = Number($('#device-time-duration').value);
  const restoreOnPunch = temporary && $('#device-time-restore-on-punch').checked;
  const postPunchDelaySeconds = Number($('#device-time-post-punch-delay').value);
  if (!date || !clock) {
    setDeviceTimeFormError('Hãy chọn đủ ngày và giờ cần đặt.');
    return;
  }
  if (temporary && (!Number.isInteger(restoreAfterSeconds) || restoreAfterSeconds < 3 || restoreAfterSeconds > 300)) {
    setDeviceTimeFormError('Thời gian hiệu lực phải từ 3 đến 300 giây.');
    return;
  }
  setDeviceTimeFormError();
  setBusy(button, true, temporary ? '⌛ Đang bật giờ tạm…' : '◷ Đang đặt giờ…');
  try {
    const normalizedClock = clock.length === 5 ? `${clock}:00` : clock;
    const result = await api('/api/device/time', {method:'POST', body:JSON.stringify({
      value:`${date}T${normalizedClock}`,
      temporary,
      restore_after_seconds:temporary ? restoreAfterSeconds : 10,
      restore_on_punch:restoreOnPunch,
      post_punch_delay_seconds:restoreOnPunch ? postPunchDelaySeconds : 3,
    })});
    setDeviceClock(result.value);
    if (result.temporary && result.session) {
      state.temporaryTime = result.session;
      syncTemporaryClock(result.session);
      state.temporaryTimeInitialized = true;
      renderTemporaryTimeSession();
      renderTimePresets();
      toast(`Đã bật giờ tạm ${result.session.duration_seconds} giây · hãy chấm vân tay ngay`);
    } else {
      state.temporaryTime = {active:false};
      renderTemporaryTimeSession();
      renderTimePresets();
      toast(`Đã đặt và giữ giờ máy: ${fmtDateTime(result.value)}`);
    }
    closeModals();
  } catch (error) { setDeviceTimeFormError(error.message); }
  finally { setBusy(button, false); }
}

async function syncHoChiMinhTime(button) {
  setBusy(button, true, '◷ Đang đồng bộ…');
  try {
    const result = await api('/api/device/time/ho-chi-minh', {method:'POST'});
    state.temporaryTime = {active:false};
    renderTemporaryTimeSession();
    renderTimePresets();
    setDeviceClock(result.value);
    toast(`Đã đặt giờ GMT+7: ${fmtDateTime(result.value)}`);
  } catch (error) { toast(error.message, 'error'); }
  finally { setBusy(button, false); }
}

function setTimePresetNowFields() {
  const dateField = $('#time-preset-date');
  const clockField = $('#time-preset-clock');
  if (!dateField || !clockField) return;
  const value = hoChiMinhNowParts();
  dateField.value = value.date;
  clockField.value = value.time;
  updateTimePresetPreview();
}

function presetDateText(value) {
  const [date] = String(value || '').replace('T', ' ').split(' ');
  const [year, month, day] = date.split('-');
  return year && month && day ? `${day}/${month}/${year}` : '—';
}

function presetClockText(value) {
  const parts = String(value || '').replace('T', ' ').split(' ');
  return parts[1] ? parts[1].slice(0, 8) : '—';
}

function selectedTimePresetMode() {
  return $('input[name="time-preset-mode"]:checked')?.value || 'temporary';
}

function selectedPresetDuration() {
  return Math.min(300, Math.max(3, Number($('#time-preset-duration')?.value || 10)));
}

function updateDurationButtons() {
  const duration = selectedPresetDuration();
  $$('[data-preset-duration]').forEach(button => button.classList.toggle('active', Number(button.dataset.presetDuration) === duration));
}

function syncTemporaryClock(session) {
  const serverNow = Date.parse(session?.server_now || '');
  if (!Number.isFinite(serverNow)) return;
  const offset = serverNow - Date.now();
  if (!Number.isFinite(state.temporaryClockOffset) || Math.abs(offset - state.temporaryClockOffset) > 1000) {
    state.temporaryClockOffset = offset;
  }
}

function renderTemporaryTimeSession() {
  const panel = $('#temporary-time-session');
  if (!panel) return;
  const session = state.temporaryTime || {active:false};
  panel.classList.toggle('hidden', !session.active);
  if (!session.active) return;
  const restoreAt = Date.parse(session.restore_at || '');
  const clockOffset = Number.isFinite(state.temporaryClockOffset) ? state.temporaryClockOffset : 0;
  const remaining = Number.isFinite(restoreAt) ? Math.max(0, Math.ceil((restoreAt - (Date.now() + clockOffset)) / 1000)) : Math.max(0, Number(session.seconds_remaining || 0));
  const duration = Math.max(1, Number(session.duration_seconds || remaining || 1));
  const progress = Math.max(0, Math.min(100, (remaining / duration) * 100));
  panel.style.setProperty('--session-progress', `${progress}%`);
  panel.classList.toggle('retrying', session.status === 'retrying');
  $('#temporary-time-countdown').textContent = session.status === 'retrying' ? '↻' : remaining;
  $('#temporary-time-target').textContent = `${presetClockText(session.value)} · ${presetDateText(session.value)}`;
  if (session.status === 'retrying') {
    $('#temporary-time-kicker').textContent = 'ĐANG THỬ KHÔI PHỤC GMT+7';
    $('#temporary-time-title').textContent = 'Thiết bị chưa nhận lệnh trả giờ';
    $('#temporary-time-detail').textContent = `Hệ thống tự thử lại mỗi 5 giây${session.last_error ? ` · ${session.last_error}` : '.'}`;
  } else if (session.punch_detected) {
    $('#temporary-time-kicker').textContent = 'ĐÃ NHẬN LƯỢT CHẤM';
    $('#temporary-time-title').textContent = `Đang giữ thêm ${remaining} giây để máy ghi dữ liệu`;
    $('#temporary-time-detail').textContent = `Mã ${session.punch_user_id || '—'} đã chấm lúc ${presetClockText(session.punch_time)}. Sau đó máy tự về GMT+7.`;
  } else {
    $('#temporary-time-kicker').textContent = session.source === 'dashboard' ? 'GIỜ TẠM TỪ TỔNG QUAN' : 'GIỜ TẠM TỪ PRESET';
    $('#temporary-time-title').textContent = session.name || 'Hãy chấm vân tay ngay';
    $('#temporary-time-detail').textContent = session.restore_on_punch
      ? `Hãy chấm vân tay ngay. Nhận lượt chấm xong sẽ giữ thêm ${session.post_punch_delay_seconds} giây rồi tự về GMT+7; tối đa ${session.duration_seconds} giây.`
      : `Hãy chấm vân tay ngay. Máy sẽ tự trở về giờ GMT+7 sau ${remaining} giây.`;
  }
}

async function loadTemporaryTimeStatus(silent = false) {
  if (state.temporaryTimePolling) return;
  state.temporaryTimePolling = true;
  const wasActive = Boolean(state.temporaryTime?.active);
  const previousSessionId = state.temporaryTime?.session_id;
  try {
    const data = await api(`/api/device/time/temporary?_=${Date.now()}`);
    state.temporaryTime = data;
    syncTemporaryClock(data);
    renderTemporaryTimeSession();
    if (wasActive !== Boolean(data.active) || previousSessionId !== data.session_id) renderTimePresets();
    if (state.temporaryTimeInitialized && wasActive && !data.active) {
      setTimePresetInlineStatus('Máy đã tự trở về đúng giờ GMT+7.');
      toast('Đã tự khôi phục giờ GMT+7');
      await refreshDeviceClock();
    }
    state.temporaryTimeInitialized = true;
  } catch (error) {
    if (!silent) toast(`Không đọc được phiên giờ tạm: ${error.message}`, 'error');
  } finally {
    state.temporaryTimePolling = false;
  }
}

async function restoreTemporaryTime(button = $('#restore-temporary-time')) {
  setBusy(button, true, '↺ Đang trả giờ…');
  try {
    const result = await api('/api/device/time/temporary/restore', {method:'POST'});
    state.temporaryTime = result;
    syncTemporaryClock(result);
    renderTemporaryTimeSession();
    if (result.value) setDeviceClock(result.value);
    setTimePresetInlineStatus('Đã trả máy về đúng giờ GMT+7.');
    toast('Đã trả máy về giờ GMT+7');
  } catch (error) {
    setTimePresetInlineStatus(`Không thể trả giờ: ${error.message}`, 'error');
    toast(error.message, 'error');
  } finally {
    setBusy(button, false);
  }
}

function timePresetEmptyHtml() {
  return '<div class="time-preset-empty"><div class="time-preset-empty-icon">◴</div><h3>Chưa có preset nào</h3><p>Tạo một mốc ngày giờ, sau đó chỉ cần chạm nút để đặt lại thời gian máy.</p><button class="btn primary open-time-preset-empty">＋ Tạo preset đầu tiên</button></div>';
}

function renderTimePresets() {
  const list = $('#time-preset-list');
  $('#time-preset-count').textContent = `${state.timePresets.length} preset`;
  list.innerHTML = state.timePresets.length ? state.timePresets.map((item, index) => {
    const temporary = Boolean(item.temporary);
    const running = temporary && state.temporaryTime?.active && Number(state.temporaryTime.preset_id) === Number(item.id);
    const modeBadges = temporary
      ? `<span class="time-preset-mode-badge temporary">⌛ TẠM ${Number(item.restore_after_seconds || 10)} GIÂY</span>${item.restore_on_punch ? '<span class="time-preset-mode-badge punch">☝ VỀ SAU LƯỢT CHẤM</span>' : ''}`
      : '<span class="time-preset-mode-badge">∞ GIỮ NGUYÊN</span>';
    const description = temporary
      ? `Tự về GMT+7 sau tối đa ${Number(item.restore_after_seconds || 10)} giây${item.restore_on_punch ? `, hoặc ${Number(item.post_punch_delay_seconds || 3)} giây sau lượt chấm` : ''}.`
      : 'Giữ mốc thời gian này cho tới khi bạn đặt lại giờ khác.';
    return `
    <article class="time-preset-card ${temporary ? 'temporary' : 'permanent'} ${running ? 'running' : ''}">
      <div class="time-preset-card-accent"></div>
      <div class="time-preset-card-head"><span>PRESET ${String(index + 1).padStart(2, '0')}</span><div><button type="button" class="time-preset-edit" data-id="${item.id}" title="Sửa preset">✎</button><button type="button" class="time-preset-delete" data-id="${item.id}" title="Xóa preset">×</button></div></div>
      <div class="time-preset-card-clock"><strong>${esc(presetClockText(item.value))}</strong><span>${esc(presetDateText(item.value))}</span></div>
      <h3>${esc(item.name)}</h3>
      <div class="time-preset-mode-row">${modeBadges}</div>
      <p class="time-preset-description">${esc(description)}</p>
      <button type="button" class="time-preset-apply" data-id="${item.id}"><span>${temporary ? '⌛' : '◷'}</span> ${running ? 'Bắt đầu lại phiên giờ tạm' : temporary ? `Bật giờ tạm ${Number(item.restore_after_seconds || 10)}s` : 'Đặt và giữ giờ'}</button>
    </article>`;
  }).join('') : timePresetEmptyHtml();
}

function setTimePresetInlineStatus(message = '', type = 'success') {
  const status = $('#time-preset-inline-status');
  if (!message) {
    status.className = 'time-preset-inline-status hidden';
    status.textContent = '';
    return;
  }
  status.className = `time-preset-inline-status ${type}`;
  status.textContent = message;
}

function setTimePresetFormError(message = '') {
  const error = $('#time-preset-form-error');
  error.textContent = message;
  error.classList.toggle('hidden', !message);
}

function updateTimePresetModeUI() {
  const temporary = selectedTimePresetMode() === 'temporary';
  const restoreOnPunch = Boolean($('#time-preset-restore-on-punch')?.checked);
  $('#temporary-preset-options')?.classList.toggle('hidden', !temporary);
  $('#post-punch-delay-wrap')?.classList.toggle('hidden', !temporary || !restoreOnPunch);
  if ($('#time-preset-duration')) $('#time-preset-duration').required = temporary;
  const note = $('#time-preset-save-note-text');
  if (note) note.textContent = temporary
    ? 'Bấm nút ngoài danh sách, chấm vân tay ngay; máy sẽ tự trở về đúng giờ GMT+7.'
    : 'Chế độ giữ nguyên không tự trả GMT+7. Một lệnh đặt giờ khác mới thay đổi thời gian máy.';
  updateDurationButtons();
  updateTimePresetPreview();
}

function updateTimePresetPreview() {
  const nameField = $('#time-preset-name');
  const dateField = $('#time-preset-date');
  const clockField = $('#time-preset-clock');
  const previewName = $('#time-preset-preview-name');
  const previewValue = $('#time-preset-preview-value');
  const previewMode = $('#time-preset-preview-mode');
  const preview = $('.time-preset-preview');
  if (!nameField || !dateField || !clockField || !previewName || !previewValue || !previewMode || !preview) return;
  const name = nameField.value.trim() || 'Tên preset';
  const temporary = selectedTimePresetMode() === 'temporary';
  const duration = selectedPresetDuration();
  previewName.textContent = name;
  previewValue.textContent = dateField.value && clockField.value ? `${clockField.value.slice(0, 8)} · ${presetDateText(dateField.value)}` : '—';
  previewMode.textContent = temporary ? `GIỜ TẠM · ${duration} GIÂY` : 'ĐẶT VÀ GIỮ NGUYÊN';
  preview.classList.toggle('temporary-preview', temporary);
  updateDurationButtons();
}

function setTimePresetDateOffset(offset) {
  const current = hoChiMinhNowParts();
  const [year, month, day] = current.date.split('-').map(Number);
  const target = new Date(Date.UTC(year, month - 1, day + offset));
  $('#time-preset-date').value = target.toISOString().slice(0, 10);
  if (!$('#time-preset-clock').value) $('#time-preset-clock').value = current.time;
  updateTimePresetPreview();
}

function openTimePresetModal(preset = null) {
  const editing = Boolean(preset);
  $('#time-preset-id').value = preset?.id || '';
  $('#time-preset-modal-eyebrow').textContent = editing ? 'CHỈNH SỬA PRESET' : 'PRESET MỚI';
  $('#time-preset-modal-title').textContent = editing ? 'Cập nhật nút đặt giờ' : 'Tạo nút đặt giờ';
  $('#time-preset-submit').textContent = editing ? 'Lưu thay đổi' : 'Tạo preset';
  $('#time-preset-name').value = preset?.name || '';
  const temporary = preset ? Boolean(preset.temporary) : true;
  const modeInput = $(`input[name="time-preset-mode"][value="${temporary ? 'temporary' : 'permanent'}"]`);
  if (modeInput) modeInput.checked = true;
  $('#time-preset-duration').value = Number(preset?.restore_after_seconds || 10);
  $('#time-preset-restore-on-punch').checked = preset ? Boolean(preset.restore_on_punch) : true;
  $('#time-preset-post-punch-delay').value = String(Number(preset?.post_punch_delay_seconds || 3));
  if (preset) {
    const [date, clock = '00:00:00'] = String(preset.value).replace('T', ' ').split(' ');
    $('#time-preset-date').value = date;
    $('#time-preset-clock').value = clock.slice(0, 8);
  } else {
    setTimePresetNowFields();
  }
  setTimePresetFormError();
  updateTimePresetModeUI();
  openModal('#time-preset-modal');
  setTimeout(() => $('#time-preset-name').focus(), 80);
}

async function loadTimePresets() {
  setTimePresetInlineStatus('Đang tải danh sách preset…', 'loading');
  try {
    const data = await api(`/api/device/time-presets?_=${Date.now()}`);
    state.timePresets = data.items;
    renderTimePresets();
    setTimePresetInlineStatus();
  } catch (error) {
    setTimePresetInlineStatus(`Không tải được preset: ${error.message}`, 'error');
    toast(error.message, 'error');
  }
}

async function saveTimePreset(event) {
  event.preventDefault();
  const button = $('#time-preset-submit');
  const presetId = Number($('#time-preset-id').value || 0);
  const name = $('#time-preset-name').value.trim();
  const date = $('#time-preset-date').value;
  const clock = $('#time-preset-clock').value;
  const temporary = selectedTimePresetMode() === 'temporary';
  const restoreAfterSeconds = Number($('#time-preset-duration').value);
  const restoreOnPunch = temporary && $('#time-preset-restore-on-punch').checked;
  const postPunchDelaySeconds = Number($('#time-preset-post-punch-delay').value);
  if (!name || !date || !clock) {
    setTimePresetFormError('Hãy nhập đủ tên nút, ngày và giờ cần lưu.');
    return;
  }
  if (temporary && (!Number.isInteger(restoreAfterSeconds) || restoreAfterSeconds < 3 || restoreAfterSeconds > 300)) {
    setTimePresetFormError('Thời gian hiệu lực phải từ 3 đến 300 giây.');
    return;
  }
  if (restoreOnPunch && (!Number.isInteger(postPunchDelaySeconds) || postPunchDelaySeconds < 1 || postPunchDelaySeconds > 30)) {
    setTimePresetFormError('Thời gian chờ sau lượt chấm phải từ 1 đến 30 giây.');
    return;
  }
  const normalizedClock = clock.length === 5 ? `${clock}:00` : clock;
  setTimePresetFormError();
  setBusy(button, true, presetId ? 'Đang lưu…' : 'Đang tạo…');
  try {
    const saved = await api(
      presetId ? `/api/device/time-presets/${presetId}` : '/api/device/time-presets',
      {method:presetId ? 'PUT' : 'POST', body:JSON.stringify({
        name,
        value:`${date}T${normalizedClock}`,
        temporary,
        restore_after_seconds:temporary ? restoreAfterSeconds : 10,
        restore_on_punch:restoreOnPunch,
        post_punch_delay_seconds:restoreOnPunch ? postPunchDelaySeconds : 3,
      })},
    );
    state.timePresets = [saved, ...state.timePresets.filter(item => item.id !== saved.id)];
    renderTimePresets();
    closeModals();
    setTimePresetInlineStatus(`Đã ${presetId ? 'cập nhật' : 'tạo'} preset “${saved.name}”.`);
    toast(`Đã ${presetId ? 'cập nhật' : 'tạo'} preset “${saved.name}”`);
  } catch (error) {
    setTimePresetFormError(error.message);
  } finally {
    setBusy(button, false);
  }
}

async function applyTimePreset(presetId, button) {
  const preset = state.timePresets.find(item => item.id === presetId);
  setBusy(button, true, preset?.temporary ? '⌛ Đang bật giờ tạm…' : '◷ Đang đặt giờ…');
  setTimePresetInlineStatus(`Đang đặt giờ máy theo preset “${preset?.name || presetId}”…`, 'loading');
  try {
    const result = await api(`/api/device/time-presets/${presetId}/apply`, {method:'POST'});
    setDeviceClock(result.value);
    if (result.temporary && result.session) {
      state.temporaryTime = result.session;
      syncTemporaryClock(result.session);
      state.temporaryTimeInitialized = true;
      renderTemporaryTimeSession();
      renderTimePresets();
      setTimePresetInlineStatus(`Giờ tạm “${result.name}” đang hiệu lực. Hãy chấm vân tay ngay; máy sẽ tự về GMT+7.`);
      toast(`Đã bật giờ tạm ${result.session.duration_seconds} giây`);
    } else {
      state.temporaryTime = {active:false};
      renderTemporaryTimeSession();
      renderTimePresets();
      setTimePresetInlineStatus(`Đã đặt và giữ giờ máy: ${presetClockText(result.value)} · ${presetDateText(result.value)} theo preset “${result.name}”.`);
      toast(`Đã đặt giờ máy theo preset “${result.name}”`);
    }
  } catch (error) {
    setTimePresetInlineStatus(`Đặt giờ thất bại: ${error.message}`, 'error');
    toast(error.message, 'error');
  } finally {
    setBusy(button, false);
  }
}

function editTimePreset(presetId) {
  const preset = state.timePresets.find(item => item.id === presetId);
  if (preset) openTimePresetModal(preset);
}

function deleteTimePreset(presetId) {
  const preset = state.timePresets.find(item => item.id === presetId);
  if (!preset) return;
  askConfirm({
    title: 'Xóa preset thời gian',
    message: `Xóa preset <strong>${esc(preset.name)}</strong>? Thao tác này không đổi giờ trên máy.`,
    button: 'Xóa preset',
    action: async () => {
      await api(`/api/device/time-presets/${presetId}`, {method:'DELETE'});
      state.timePresets = state.timePresets.filter(item => item.id !== presetId);
      renderTimePresets();
      setTimePresetInlineStatus(`Đã xóa preset “${preset.name}”.`);
      toast(`Đã xóa preset “${preset.name}”`);
    },
  });
}

function revertCorrection(item) {
  askConfirm({title:'Hoàn tác điều chỉnh', message:`Khôi phục thời gian gốc <strong>${esc(fmtDateTime(item.original_time))}</strong>?`, button:'Hoàn tác', action:async()=>{
    await api(`/api/attendance/${item.id}/correction`, {method:'DELETE'}); toast('Đã khôi phục dữ liệu gốc'); loadAttendance(); loadDashboard();
  }});
}

function scheduleLiveAttendancePoll(delay = 0) {
  if (state.livePollTimer) clearTimeout(state.livePollTimer);
  state.livePollTimer = null;
  if (document.hidden) return;
  state.livePollTimer = setTimeout(() => {
    state.livePollTimer = null;
    pollLiveAttendance();
  }, delay);
}

async function pollLiveAttendance() {
  if (state.livePolling || document.hidden) return;
  state.livePolling = true;
  const controller = new AbortController();
  state.liveAbortController = controller;
  let nextDelay = 50;
  try {
    const query = state.liveAttendanceId === null ? '' : `?after_id=${state.liveAttendanceId}&wait=10`;
    const data = await api(`/api/attendance/live${query}`, {signal:controller.signal});
    const online = Boolean(data.capture?.online);
    $('#live-capture-dot').classList.toggle('offline', !online);
    $('#live-capture-label').textContent = online ? 'Đang theo dõi trực tiếp từ máy' : 'Mất kết nối live · đang tự kết nối lại';
    if (data.items.length) {
      const newest = data.items[data.items.length - 1];
      state.liveAttendanceId = newest.id;
      $('#live-last-event').textContent = `${newest.name || `Mã ${newest.user_id}`} · ${fmtTime(newest.timestamp)}`;
      const jobs = [loadDashboard(), loadAttendanceCoverage()];
      if ($('#page-attendance').classList.contains('active')) jobs.push(loadAttendance(1));
      if (state.temporaryTime?.active) jobs.push(loadTemporaryTimeStatus(true));
      await Promise.all(jobs);
    } else {
      state.liveAttendanceId = data.latest_id;
      if (data.capture?.last_event) $('#live-last-event').textContent = `Lượt gần nhất · ${fmtDateTime(data.capture.last_event)}`;
    }
  } catch (error) {
    if (error.name === 'AbortError') return;
    $('#live-capture-dot').classList.add('offline');
    $('#live-capture-label').textContent = 'Không đọc được trạng thái live';
    nextDelay = 1500;
  } finally {
    state.livePolling = false;
    if (state.liveAbortController === controller) state.liveAbortController = null;
    scheduleLiveAttendancePoll(nextDelay);
  }
}

async function loadFingerprintTemplates(button = $('#load-templates-btn')) {
  setBusy(button, true, 'Đang đọc mẫu…');
  $('#fingerprint-table').innerHTML = '<tr><td colspan="6"><div class="empty">Đang đọc get_templates() từ thiết bị…</div></td></tr>';
  try {
    const data = await api('/api/device/templates');
    $('#fingerprint-summary').textContent = `${data.total} mẫu của ${data.users} nhân viên`;
    $('#fingerprint-count').textContent = `${data.total} mẫu vân tay · ${data.users} UID`;
    $('#fingerprint-table').innerHTML = data.items.length ? data.items.map(item => `<tr><td><strong>${esc(item.name || 'Chưa có tên')}</strong></td><td>${esc(item.user_id)}</td><td>${item.uid}</td><td>Ngón ${item.finger_id}</td><td><span class="badge ${item.valid ? 'success' : 'warn'}">${item.valid ? 'Hợp lệ' : 'Không hợp lệ'}</span></td><td>${item.size.toLocaleString('vi-VN')} byte</td></tr>`).join('') : '<tr><td colspan="6"><div class="empty">Thiết bị chưa có mẫu vân tay.</div></td></tr>';
  } catch (error) {
    $('#fingerprint-summary').textContent = 'Không đọc được mẫu vân tay';
    $('#fingerprint-table').innerHTML = `<tr><td colspan="6"><div class="empty">${esc(error.message)}</div></td></tr>`;
    toast(error.message, 'error');
  } finally {
    setBusy(button, false);
  }
}

function openNetworkScan() {
  $('#network-scan-cidr').value = '';
  $('#network-scan-results').classList.add('hidden');
  $('#network-scan-table').innerHTML = '';
  openModal('#network-scan-modal');
}

function renderScanResults(data) {
  const devices = data.devices || data.candidates || [];
  const scanned = data.cidr && data.scanned_hosts ? `Đã quét ${data.scanned_hosts} IP trong ${data.cidr} (${data.elapsed_seconds ?? '?'} giây) · ${data.open_port_hosts} IP mở cổng 4370 · tìm thấy ${devices.length} máy ZKTeco` : `Tìm thấy ${devices.length} máy ZKTeco trong mạng LAN`;
  $('#network-scan-summary').textContent = data.hint && !devices.length ? `${scanned} — ${data.hint}` : scanned;
  $('#network-scan-table').innerHTML = devices.length ? devices.map(item => `<tr><td><strong class="scan-ip">${esc(item.ip)}</strong><small>${esc(fmtDateTime(item.time))}</small></td><td>${esc(item.platform || 'ZKTeco')}</td><td>${esc(item.serial_number || '—')}</td><td>${esc(item.mac || '—')}</td><td><button type="button" class="btn primary connect-ip" data-ip="${esc(item.ip)}">Kết nối</button> <button type="button" class="btn subtle copy-ip" data-ip="${esc(item.ip)}">Sao chép IP</button></td></tr>`).join('') : '<tr><td colspan="5"><div class="empty">Không tìm thấy máy ZKTeco trong dải mạng này.</div></td></tr>';
  $('#network-scan-results').classList.remove('hidden');
}

function finishAutoConnect(data) {
  const adopted = data.adopted;
  if (!adopted) {
    renderScanResults({devices: data.candidates || []});
    toast('Tìm thấy nhiều máy ZKTeco, hãy bấm Kết nối ở đúng máy của mình', 'error');
    return;
  }
  document.querySelectorAll('.device-ip-label').forEach(el => { el.textContent = adopted.ip; });
  toast(`Đã kết nối máy ZKTeco tại ${adopted.ip}${adopted.persisted ? ' · đã nhớ cho lần sau' : ' · IP mới chỉ áp dụng lần chạy này'}`);
  closeModals();
  loadDashboard();
  loadDevice(true);
}

async function connectDeviceIp(ip, button) {
  setBusy(button, true, 'Đang kết nối…');
  try {
    const data = await api('/api/device/auto-connect', {method:'POST', body: JSON.stringify({ip})});
    finishAutoConnect(data);
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    setBusy(button, false);
  }
}

async function manualConnectDevice(button) {
  const ip = $('#manual-device-ip')?.value.trim() || '';
  if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(ip)) {
    toast('Hãy nhập đúng địa chỉ IP, ví dụ 192.168.1.200', 'error');
    return;
  }
  setBusy(button, true, 'Đang kết nối…');
  try {
    const data = await api('/api/device/auto-connect', {method:'POST', body: JSON.stringify({ip})});
    finishAutoConnect(data);
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    setBusy(button, false);
  }
}

async function autoConnectDevice(button) {
  setBusy(button, true, 'Đang dò trong LAN…');
  try {
    const cidr = $('#network-scan-cidr')?.value.trim() || '';
    const data = await api('/api/device/auto-connect', {method:'POST', body: JSON.stringify(cidr ? {cidr} : {})});
    if (data.adopted) {
      finishAutoConnect(data);
    } else {
      openModal('#network-scan-modal');
      renderScanResults({devices: data.candidates || []});
      toast('Tìm thấy nhiều máy ZKTeco, hãy bấm Kết nối ở đúng máy của mình');
    }
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    setBusy(button, false);
  }
}

async function scanNetwork(event) {
  event.preventDefault();
  const button = $('#network-scan-form button[type=submit]');
  const cidr = $('#network-scan-cidr').value.trim();
  setBusy(button, true, 'Đang quét mạng LAN…');
  try {
    const query = cidr ? `?cidr=${encodeURIComponent(cidr)}` : '';
    const data = await api(`/api/device/discover${query}`);
    renderScanResults(data);
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    setBusy(button, false);
  }
}

async function copyIp(ip) {
  try {
    await navigator.clipboard.writeText(ip);
  } catch (_) {
    const field = document.createElement('textarea');
    field.value = ip; document.body.append(field); field.select();
    document.execCommand('copy'); field.remove();
  }
  toast(`Đã sao chép IP ${ip}`);
}

const actionNames = {setup:'Khởi tạo',login:'Đăng nhập',logout:'Đăng xuất',sync:'Đồng bộ',create:'Thêm',update:'Chỉnh sửa',delete:'Xóa',correct:'Điều chỉnh giờ',manual_attendance:'Dữ liệu cục bộ cũ',device_pin_attendance:'Chấm PIN trên máy',device_pin_timeout:'Chờ PIN hết hạn',revert:'Hoàn tác',export:'Xuất dữ liệu',set_time:'Chỉnh giờ máy',create_time_preset:'Tạo preset giờ',update_time_preset:'Sửa preset giờ',apply_time_preset:'Áp dụng preset giờ',temporary_time_punch_detected:'Nhận lượt chấm giờ tạm',restore_temporary_time:'Khôi phục GMT+7',delete_time_preset:'Xóa preset giờ',test_voice:'Kiểm tra loa',discover_device:'Dò IP thiết bị',auto_connect_device:'Tự dò & kết nối',restart:'Khởi động lại'};
async function loadAudit() {
  try {
    const data = await api('/api/audit?limit=100'); $('#audit-count').textContent = `${data.total} sự kiện được bảo vệ`;
    $('#audit-table').innerHTML = data.items.length ? data.items.map(item => {
      const details = JSON.stringify(item.details); return `<tr><td>${esc(fmtDateTime(item.created_at))}</td><td><strong>${esc(item.actor)}</strong></td><td><span class="badge info">${esc(actionNames[item.action] || item.action)}</span></td><td>${esc(item.entity_type)}${item.entity_id ? ` · ${esc(item.entity_id)}`:''}</td><td title="${esc(details)}">${esc(details.length > 80 ? details.slice(0,80)+'…':details)}</td></tr>`;
    }).join('') : '<tr><td colspan="5"><div class="empty">Chưa có sự kiện.</div></td></tr>';
  } catch (error) { toast(error.message, 'error'); }
}

function bindEvents() {
  $$('.nav-item[data-page]').forEach(x => x.addEventListener('click', () => navigate(x.dataset.page)));
  $$('[data-goto]').forEach(x => x.addEventListener('click', () => navigate(x.dataset.goto)));
  $('#menu-btn').addEventListener('click', () => $('#sidebar').classList.toggle('open'));
  $('#sync-btn').addEventListener('click', event => sync(event.currentTarget));
  $('#logout-btn')?.addEventListener('click', async () => { await api('/api/logout',{method:'POST'}); location.reload(); });
  let searchTimer; $('#employee-search').addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadEmployees, 250); });
  $('#employee-table').addEventListener('click', event => {
    const view = event.target.closest('.view-employee-timesheet');
    if (view) openEmployeeTimesheet(state.employees.find(x => x.id === Number(view.dataset.id)));
  });
  $('#load-employee-timesheet').addEventListener('click', loadEmployeeTimesheet);
  $('#employee-timesheet-month').addEventListener('change', loadEmployeeTimesheet);
  $('#filter-attendance').addEventListener('click', () => loadAttendance(1));
  $('#attendance-filter-mode').addEventListener('change', () => { updateAttendanceFilterUI(); loadAttendance(1); });
  $('#attendance-month').addEventListener('change', () => loadAttendance(1));
  $('#previous-month').addEventListener('click', () => shiftAttendanceMonth(-1));
  $('#next-month').addEventListener('click', () => shiftAttendanceMonth(1));
  $('#today-attendance').addEventListener('click', () => {
    const today = toLocalDateTimeInput().slice(0,10);
    $('#attendance-filter-mode').value = 'range';
    $('#attendance-start').value = today; $('#attendance-end').value = today;
    updateAttendanceFilterUI(); loadAttendance(1);
  });
  $$('[data-attendance-view]').forEach(button => button.addEventListener('click', () => {
    state.attendanceView = button.dataset.attendanceView;
    $$('[data-attendance-view]').forEach(item => item.classList.toggle('active', item === button));
    loadAttendance(1);
  }));
  $('#attendance-search').addEventListener('keydown', e => { if(e.key === 'Enter') loadAttendance(1); });
  $('#prev-page').addEventListener('click', () => loadAttendance(state.attendancePage - 1)); $('#next-page').addEventListener('click', () => loadAttendance(state.attendancePage + 1));
  $('#attendance-table').addEventListener('click', event => {
    const edit = event.target.closest('.edit-punch');
    if (edit) {
      const id = Number(edit.dataset.id);
      const item = state.attendanceView === 'raw' ? state.attendance.find(x => x.id === id) : state.attendance.find(x => x.punches?.some(punch => punch.id === id));
      const punch = state.attendanceView === 'raw' && item ? {id:item.id,effective_time:item.effective_time,reason:item.reason} : item?.punches?.find(punch => punch.id === id);
      if (item && punch) openCorrection(punch, item, edit.dataset.kind);
    }
  });
  $('#correction-form').addEventListener('submit', saveCorrection);
  $('#device-time-form').addEventListener('submit', saveDeviceTime);
  $('#device-time-now').addEventListener('click', setHoChiMinhTimeFields);
  $('#device-time-date').addEventListener('change', updateDeviceTimePreview);
  $('#device-time-clock').addEventListener('input', updateDeviceTimePreview);
  $$('input[name="device-time-mode"]').forEach(input => input.addEventListener('change', updateDeviceTimeModeUI));
  $('#device-time-duration').addEventListener('input', updateDeviceTimePreview);
  $('#device-time-restore-on-punch').addEventListener('change', updateDeviceTimeModeUI);
  $$('[data-device-time-duration]').forEach(button => button.addEventListener('click', () => {
    $('#device-time-duration').value = button.dataset.deviceTimeDuration;
    updateDeviceTimePreview();
  }));
  $$('[data-minute-adjust]').forEach(button => button.addEventListener('click', () => adjustDeviceTime(Number(button.dataset.minuteAdjust))));
  $('#open-time-preset')?.addEventListener('click', () => openTimePresetModal());
  $('#refresh-time-presets')?.addEventListener('click', () => Promise.all([loadTimePresets(), loadTemporaryTimeStatus()]));
  $('#time-preset-form')?.addEventListener('submit', saveTimePreset);
  $('#time-preset-now')?.addEventListener('click', setTimePresetNowFields);
  $('#time-preset-name')?.addEventListener('input', updateTimePresetPreview);
  $('#time-preset-date')?.addEventListener('change', updateTimePresetPreview);
  $('#time-preset-clock')?.addEventListener('input', updateTimePresetPreview);
  $$('input[name="time-preset-mode"]').forEach(input => input.addEventListener('change', updateTimePresetModeUI));
  $('#time-preset-duration')?.addEventListener('input', updateTimePresetPreview);
  $('#time-preset-restore-on-punch')?.addEventListener('change', updateTimePresetModeUI);
  $$('[data-preset-duration]').forEach(button => button.addEventListener('click', () => {
    $('#time-preset-duration').value = button.dataset.presetDuration;
    updateTimePresetPreview();
  }));
  $('#restore-temporary-time')?.addEventListener('click', event => restoreTemporaryTime(event.currentTarget));
  $$('[data-preset-day-offset]').forEach(button => button.addEventListener('click', () => setTimePresetDateOffset(Number(button.dataset.presetDayOffset))));
  $('#time-preset-list')?.addEventListener('click', event => {
    if (event.target.closest('.open-time-preset-empty') || event.target.closest('#empty-create-time-preset')) {
      openTimePresetModal();
      return;
    }
    const apply = event.target.closest('.time-preset-apply');
    if (apply) {
      applyTimePreset(Number(apply.dataset.id), apply);
      return;
    }
    const edit = event.target.closest('.time-preset-edit');
    if (edit) {
      editTimePreset(Number(edit.dataset.id));
      return;
    }
    const remove = event.target.closest('.time-preset-delete');
    if (remove) deleteTimePreset(Number(remove.dataset.id));
  });
  $('#export-btn').addEventListener('click', openExportMenu);
  $('#export-form').addEventListener('submit', exportAttendance);
  $$('input[name="export-period"]').forEach(input => input.addEventListener('change', updateExportFields));
  $('#refresh-device').addEventListener('click', () => loadDevice());
  $('#set-time-btn').addEventListener('click', event => syncHoChiMinhTime(event.currentTarget));
  $('#custom-device-time-btn').addEventListener('click', openDeviceTime);
  $('#load-templates-btn').addEventListener('click', event => loadFingerprintTemplates(event.currentTarget));
  $('#refresh-templates-btn').addEventListener('click', event => loadFingerprintTemplates(event.currentTarget));
  $('#scan-network-btn').addEventListener('click', openNetworkScan);
  $('#auto-connect-btn')?.addEventListener('click', event => autoConnectDevice(event.currentTarget));
  $('#auto-connect-modal-btn')?.addEventListener('click', event => autoConnectDevice(event.currentTarget));
  $('#manual-connect-btn')?.addEventListener('click', event => manualConnectDevice(event.currentTarget));
  $('#network-scan-form').addEventListener('submit', scanNetwork);
  $('#network-scan-table').addEventListener('click', event => {
    const connectButton = event.target.closest('.connect-ip');
    if (connectButton) { connectDeviceIp(connectButton.dataset.ip, connectButton); return; }
    const button = event.target.closest('.copy-ip');
    if (button) copyIp(button.dataset.ip);
  });
  $('#restart-btn').addEventListener('click', () => askConfirm({title:'Khởi động lại thiết bị',message:'Thiết bị sẽ tạm ngắt kết nối. Nhập <strong>KHOI DONG LAI</strong> để tiếp tục.',expected:'KHOI DONG LAI',button:'Khởi động lại',action:async confirmation=>{await api('/api/device/restart',{method:'POST',body:JSON.stringify({confirmation})});toast('Đã gửi lệnh khởi động lại')}}));
  $('#refresh-audit').addEventListener('click', loadAudit); $('#confirm-submit').addEventListener('click', () => state.confirmAction?.());
  $$('.close-modal').forEach(x => x.addEventListener('click', closeModals));
  $$('.modal-backdrop').forEach(x => x.addEventListener('click', e => { if(e.target === e.currentTarget) closeModals(); }));
  document.addEventListener('keydown', e => { if(e.key === 'Escape') closeModals(); });
}

async function init() {
  bindEvents();
  const end = new Date();
  $('#attendance-month').value = currentMonth();
  const currentRange = monthBounds(currentMonth());
  $('#attendance-start').value = currentRange.start; $('#attendance-end').value = currentRange.end;
  setTimePresetNowFields();
  updateAttendanceFilterUI();
  $('#today-label').textContent = new Intl.DateTimeFormat('vi-VN',{weekday:'long'}).format(end);
  try { const me = await api('/api/me'); $('#avatar').textContent = initials(me.username); } catch (_) {}
  await Promise.all([loadDashboard(), loadDevice(true), loadAttendanceCoverage(), loadTemporaryTimeStatus(true)]);
  renderDeviceClock();
  renderTemporaryTimeSession();
  await pollLiveAttendance();
  setInterval(renderDeviceClock, 1000);
  setInterval(() => { if (state.temporaryTime?.active) renderTemporaryTimeSession(); }, 500);
  setInterval(() => { if (!document.hidden) refreshDeviceClock(); }, 15000);
  setInterval(() => { if (!document.hidden && state.temporaryTime?.active) loadTemporaryTimeStatus(true); }, 1500);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (state.livePollTimer) clearTimeout(state.livePollTimer);
      state.livePollTimer = null;
      state.liveAbortController?.abort();
      return;
    }
    refreshDeviceClock();
    scheduleLiveAttendancePoll();
    loadTemporaryTimeStatus(true);
  });
  window.addEventListener('pagehide', () => {
    if (state.livePollTimer) clearTimeout(state.livePollTimer);
    state.livePollTimer = null;
    state.liveAbortController?.abort();
  }, {once:true});
}

init();
