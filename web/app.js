/**
 * 出差助理管理后端 - 前端逻辑
 *
 * 与 /api/v1/* REST API 交互,管理员Token通过localStorage持久化
 */

const API_BASE = '/api/v1';
const PAGE_SIZE = 20;

const state = {
  token: localStorage.getItem('admin_token') || '',
  accountPage: 0,
  bookingPage: 0,
  approvalPage: 0,
  accountTotal: 0,
  bookingTotal: 0,
  approvalTotal: 0,
};

// ===== 工具函数 =====

function $(id) { return document.getElementById(id); }

function showToast(msg, type = 'info') {
  const toast = $('toast');
  toast.textContent = msg;
  toast.className = `toast show ${type}`;
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => toast.classList.remove('show'), 3000);
}

function fmtDate(s) {
  if (!s) return '-';
  return s.replace('T', ' ').slice(0, 19);
}

function fmtPrice(cents) {
  if (cents == null) return '-';
  return `¥${(cents / 100).toFixed(2)}`;
}

function escapeHtml(s) {
  if (s == null) return '';
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function statusBadge(status) {
  const map = {
    1: { cls: 'badge-success', text: '启用' },
    0: { cls: 'badge-warning', text: '禁用' },
    '-1': { cls: 'badge-danger', text: '已删除' },
    pending: { cls: 'badge-warning', text: '待处理' },
    approved: { cls: 'badge-success', text: '已通过' },
    rejected: { cls: 'badge-danger', text: '已驳回' },
    cancelled: { cls: 'badge-default', text: '已撤销' },
    confirmed: { cls: 'badge-success', text: '已确认' },
    completed: { cls: 'badge-info', text: '已完成' },
    paid: { cls: 'badge-success', text: '已支付' },
    unpaid: { cls: 'badge-warning', text: '未支付' },
  };
  const m = map[status] || { cls: 'badge-default', text: status };
  return `<span class="badge ${m.cls}">${escapeHtml(m.text)}</span>`;
}

async function api(path, opts = {}) {
  if (!state.token) {
    showToast('请先输入管理员Token', 'error');
    throw new Error('No token');
  }
  const headers = {
    'Content-Type': 'application/json',
    Authorization: `Bearer ${state.token}`,
    ...(opts.headers || {}),
  };
  const res = await fetch(API_BASE + path, { ...opts, headers });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data.detail || data.message || msg;
    } catch (e) { /* ignore parse failure */ }
    throw new Error(msg);
  }
  if (res.status === 204) return null;
  return res.json();
}

// ===== Tab切换 =====

document.querySelectorAll('.nav-item').forEach((el) => {
  el.addEventListener('click', (e) => {
    e.preventDefault();
    document.querySelectorAll('.nav-item').forEach((n) => n.classList.remove('active'));
    document.querySelectorAll('.tab-pane').forEach((n) => n.classList.remove('active'));
    el.classList.add('active');
    const tab = el.dataset.tab;
    $(tab).classList.add('active');
    if (tab === 'accounts') loadAccounts();
    else if (tab === 'bookings') loadBookings();
    else if (tab === 'approvals') loadApprovals();
    else if (tab === 'logs') loadLogs();
  });
});

// ===== Token管理 =====

$('saveTokenBtn').addEventListener('click', async () => {
  state.token = $('adminToken').value.trim();
  localStorage.setItem('admin_token', state.token);
  showToast('Token 已保存,正在测试连接...');
  try {
    await api('/accounts?limit=1');
    $('connStatus').textContent = '已连接';
    $('connStatus').className = 'conn-status online';
    showToast('连接成功', 'success');
    loadAccounts();
  } catch (e) {
    $('connStatus').textContent = '连接失败';
    $('connStatus').className = 'conn-status error';
    showToast(`连接失败: ${e.message}`, 'error');
  }
});

if (state.token) {
  $('adminToken').value = state.token;
}

// ===== 弹窗 =====

function openModal(id) {
  $(id).classList.add('show');
}

function closeModal(id) {
  $(id).classList.remove('show');
}

function openAccountModal() {
  $('accountForm').reset();
  openModal('accountModal');
}

function openApprovalModal() {
  $('approvalForm').reset();
  openModal('approvalModal');
}

function openDecisionModal(recordId, action) {
  const form = $('decisionForm');
  form.reset();
  form.elements.record_id.value = recordId;
  form.elements.action.value = action;
  $('decisionTitle').textContent = action === 'approve' ? '审批通过' : '审批驳回';
  openModal('decisionModal');
}

function showDetail(title, obj) {
  $('detailTitle').textContent = title;
  $('detailContent').textContent = JSON.stringify(obj, null, 2);
  openModal('detailModal');
}

// ===== 账户管理 =====

async function loadAccounts() {
  const userFilter = $('accFilter').value.trim();
  const statusFilter = $('accStatusFilter').value;

  const params = new URLSearchParams({
    offset: state.accountPage * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  if (statusFilter !== '') params.set('status_filter', statusFilter);

  try {
    const data = await api(`/accounts?${params}`);
    state.accountTotal = data.total;
    let items = data.items || [];
    if (userFilter) {
      items = items.filter((a) => a.user_id.includes(userFilter));
    }
    renderAccounts(items);
    $('accTotal').textContent = `共 ${data.total} 条`;
    $('accPage').textContent = `第 ${state.accountPage + 1} 页`;
  } catch (e) {
    showToast(`加载失败: ${e.message}`, 'error');
  }
}

function renderAccounts(items) {
  const tbody = $('accountTbody');
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty">暂无数据</td></tr>';
    return;
  }
  tbody.innerHTML = items.map((a) => `
    <tr>
      <td><strong>${escapeHtml(a.user_id)}</strong></td>
      <td>${escapeHtml(a.enterprise_id || '-')}</td>
      <td>${statusBadge(a.status)}</td>
      <td>${fmtDate(a.last_active_at)}</td>
      <td>${fmtDate(a.created_at)}</td>
      <td>
        <button class="btn btn-sm" onclick="viewAccount('${escapeHtml(a.user_id)}')">查看</button>
        ${a.status === 1
          ? `<button class="btn btn-sm" onclick="setAccountStatus('${escapeHtml(a.user_id)}', 'disable')">禁用</button>`
          : `<button class="btn btn-sm btn-success" onclick="setAccountStatus('${escapeHtml(a.user_id)}', 'enable')">启用</button>`
        }
        <button class="btn btn-sm btn-danger" onclick="deleteAccount('${escapeHtml(a.user_id)}')">删除</button>
      </td>
    </tr>
  `).join('');
}

function changeAccPage(delta) {
  const next = state.accountPage + delta;
  if (next < 0) return;
  if (next * PAGE_SIZE >= state.accountTotal && delta > 0) return;
  state.accountPage = next;
  loadAccounts();
}

async function viewAccount(userId) {
  try {
    const data = await api(`/accounts/${encodeURIComponent(userId)}`);
    showDetail(`账户详情 - ${userId}`, data);
  } catch (e) {
    showToast(`查询失败: ${e.message}`, 'error');
  }
}

async function setAccountStatus(userId, action) {
  if (!confirm(`确定要${action === 'disable' ? '禁用' : '启用'}用户 ${userId} 吗?`)) return;
  try {
    await api(`/accounts/${encodeURIComponent(userId)}/${action}`, { method: 'POST' });
    showToast('操作成功', 'success');
    loadAccounts();
  } catch (e) {
    showToast(`操作失败: ${e.message}`, 'error');
  }
}

async function deleteAccount(userId) {
  if (!confirm(`确定要软删除用户 ${userId} 吗?`)) return;
  try {
    await api(`/accounts/${encodeURIComponent(userId)}?soft_delete=true`, { method: 'DELETE' });
    showToast('账户已删除', 'success');
    loadAccounts();
  } catch (e) {
    showToast(`删除失败: ${e.message}`, 'error');
  }
}

async function submitAccount(e) {
  e.preventDefault();
  const form = e.target;
  const fd = new FormData(form);
  const payload = {
    user_id: fd.get('user_id').trim(),
    verify_key: fd.get('verify_key') === 'on',
  };
  // 美团凭据可选：留空则该用户使用 .env 全局默认凭据
  const enterpriseId = fd.get('enterprise_id').trim();
  const accessKey = fd.get('access_key').trim();
  const secretKey = fd.get('secret_key').trim();
  if (enterpriseId) payload.enterprise_id = enterpriseId;
  if (accessKey) payload.access_key = accessKey;
  if (secretKey) payload.secret_key = secretKey;
  const prefRaw = fd.get('preferences').trim();
  if (prefRaw) {
    try {
      payload.preferences = JSON.parse(prefRaw);
    } catch (err) {
      showToast('用户偏好必须是有效的JSON', 'error');
      return;
    }
  }
  try {
    await api('/accounts', { method: 'POST', body: JSON.stringify(payload) });
    showToast('账户创建成功', 'success');
    closeModal('accountModal');
    loadAccounts();
  } catch (e) {
    showToast(`创建失败: ${e.message}`, 'error');
  }
}

// ===== 订单信息 =====

async function loadBookings() {
  const userFilter = $('bkUserFilter').value.trim();
  const typeFilter = $('bkTypeFilter').value;
  const statusFilter = $('bkStatusFilter').value;

  const params = new URLSearchParams({
    offset: state.bookingPage * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  if (userFilter) params.set('user_id', userFilter);
  if (typeFilter) params.set('booking_type', typeFilter);
  if (statusFilter) params.set('order_status', statusFilter);

  try {
    const data = await api(`/bookings?${params}`);
    state.bookingTotal = data.total;
    renderBookings(data.items || []);
    $('bkTotal').textContent = `共 ${data.total} 条`;
    $('bkPage').textContent = `第 ${state.bookingPage + 1} 页`;
  } catch (e) {
    showToast(`加载失败: ${e.message}`, 'error');
  }
}

function bookingTypeLabel(type) {
  const map = {
    flight: '机票',
    hotel: '酒店',
    train: '火车票',
    ticket: '门票',
    cruise: '邮轮',
    holiday: '度假',
  };
  return map[type] || type;
}

function renderBookings(items) {
  const tbody = $('bookingTbody');
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="9" class="empty">暂无数据</td></tr>';
    return;
  }
  tbody.innerHTML = items.map((b) => `
    <tr>
      <td>${b.id}</td>
      <td>${escapeHtml(b.user_id)}</td>
      <td>${bookingTypeLabel(b.booking_type)}</td>
      <td>${escapeHtml(b.order_id || '-')}</td>
      <td>${statusBadge(b.order_status)}</td>
      <td>${fmtPrice(b.total_price)}</td>
      <td>${statusBadge(b.payment_status || 'unpaid')}</td>
      <td>${fmtDate(b.created_at)}</td>
      <td>
        <button class="btn btn-sm" onclick="viewBooking(${b.id})">查看</button>
        ${b.payment_url
          ? `<a class="btn btn-sm btn-primary" href="${escapeHtml(b.payment_url)}" target="_blank">支付</a>`
          : ''
        }
        ${b.order_status !== 'cancelled' && b.order_status !== 'completed'
          ? `<button class="btn btn-sm btn-danger" onclick="cancelOrder(${b.id}, '${escapeHtml(b.user_id)}')">取消</button>`
          : ''
        }
      </td>
    </tr>
  `).join('');
}

async function cancelOrder(id, userId) {
  if (!confirm(`确定取消订单 #${id} 吗？已支付订单将退款回预存账户。`)) return;
  try {
    await api(`/orders/${id}/cancel?user_id=${encodeURIComponent(userId)}`, { method: 'POST' });
    showToast('订单已取消', 'success');
    loadBookings();
  } catch (e) {
    showToast(`取消失败: ${e.message}`, 'error');
  }
}

function changeBkPage(delta) {
  const next = state.bookingPage + delta;
  if (next < 0) return;
  if (next * PAGE_SIZE >= state.bookingTotal && delta > 0) return;
  state.bookingPage = next;
  loadBookings();
}

async function viewBooking(id) {
  try {
    const data = await api(`/bookings/${id}`);
    showDetail(`订单详情 - #${id}`, data);
  } catch (e) {
    showToast(`查询失败: ${e.message}`, 'error');
  }
}

// ===== 审批申报 =====

async function loadApprovals() {
  const userFilter = $('apUserFilter').value.trim();
  const statusFilter = $('apStatusFilter').value;

  const params = new URLSearchParams({
    offset: state.approvalPage * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  if (userFilter) params.set('user_id', userFilter);
  if (statusFilter) params.set('approval_status', statusFilter);

  try {
    const data = await api(`/approvals?${params}`);
    state.approvalTotal = data.total;
    renderApprovals(data.items || []);
    $('apTotal').textContent = `共 ${data.total} 条`;
    $('apPage').textContent = `第 ${state.approvalPage + 1} 页`;
  } catch (e) {
    showToast(`加载失败: ${e.message}`, 'error');
  }
}

function renderApprovals(items) {
  const tbody = $('approvalTbody');
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="9" class="empty">暂无数据</td></tr>';
    return;
  }
  tbody.innerHTML = items.map((a) => `
    <tr>
      <td>${a.id}</td>
      <td>${escapeHtml(a.applicant_name)}<br><small style="color:#9ba9b6">${escapeHtml(a.user_id)}</small></td>
      <td>${escapeHtml(a.destination)}</td>
      <td>${escapeHtml(a.start_date)} ~ ${escapeHtml(a.end_date)}</td>
      <td>${fmtPrice(a.estimated_cost)}</td>
      <td>${escapeHtml(a.approver || '-')}</td>
      <td>${statusBadge(a.approval_status)}</td>
      <td>${fmtDate(a.created_at)}</td>
      <td>
        <button class="btn btn-sm" onclick="viewApproval(${a.id})">查看</button>
        ${a.approval_status === 'pending' ? `
          <button class="btn btn-sm btn-success" onclick="openDecisionModal(${a.id}, 'approve')">通过</button>
          <button class="btn btn-sm btn-danger" onclick="openDecisionModal(${a.id}, 'reject')">驳回</button>
        ` : ''}
      </td>
    </tr>
  `).join('');
}

function changeApPage(delta) {
  const next = state.approvalPage + delta;
  if (next < 0) return;
  if (next * PAGE_SIZE >= state.approvalTotal && delta > 0) return;
  state.approvalPage = next;
  loadApprovals();
}

async function viewApproval(id) {
  try {
    const data = await api(`/approvals/${id}`);
    showDetail(`审批详情 - #${id}`, data);
  } catch (e) {
    showToast(`查询失败: ${e.message}`, 'error');
  }
}

async function submitApproval(e) {
  e.preventDefault();
  const form = e.target;
  const fd = new FormData(form);
  const cost = fd.get('estimated_cost');
  const payload = {
    user_id: fd.get('user_id').trim(),
    applicant_name: fd.get('applicant_name').trim(),
    trip_type: fd.get('trip_type'),
    destination: fd.get('destination').trim(),
    start_date: fd.get('start_date'),
    end_date: fd.get('end_date'),
    reason: fd.get('reason').trim(),
    approver: fd.get('approver').trim() || null,
    estimated_cost: cost ? Math.round(parseFloat(cost) * 100) : null,
  };
  try {
    await api('/approvals', { method: 'POST', body: JSON.stringify(payload) });
    showToast('申请提交成功', 'success');
    closeModal('approvalModal');
    loadApprovals();
  } catch (e) {
    showToast(`提交失败: ${e.message}`, 'error');
  }
}

async function submitDecision(e) {
  e.preventDefault();
  const form = e.target;
  const fd = new FormData(form);
  const recordId = fd.get('record_id');
  const action = fd.get('action');
  const payload = {
    approver: fd.get('approver').trim(),
    comment: fd.get('comment').trim() || null,
  };
  try {
    await api(`/approvals/${recordId}/${action}`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    showToast(action === 'approve' ? '审批通过' : '已驳回', 'success');
    closeModal('decisionModal');
    loadApprovals();
  } catch (e) {
    showToast(`操作失败: ${e.message}`, 'error');
  }
}

// ===== 系统日志 =====

function logLevelClass(level) {
  const map = {
    ERROR: 'badge-danger',
    WARNING: 'badge-warning',
    INFO: 'badge-info',
    DEBUG: 'badge-default',
  };
  return map[(level || '').toUpperCase()] || 'badge-default';
}

async function loadLogs() {
  const level = $('logLevelFilter').value;
  const keyword = $('logKeyword').value.trim();
  const limit = $('logLimit').value || '200';

  const params = new URLSearchParams({ limit });
  if (level) params.set('level', level);
  if (keyword) params.set('keyword', keyword);

  try {
    const data = await api(`/logs?${params}`);
    renderLogs(data.items || []);
    $('logTotal').textContent = `共 ${data.total} 条`;
    $('logFile').textContent = data.exists
      ? `日志文件：${data.log_file}`
      : `日志文件不存在：${data.log_file}`;
  } catch (e) {
    showToast(`加载失败: ${e.message}`, 'error');
  }
}

function renderLogs(items) {
  const tbody = $('logTbody');
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="empty">暂无日志</td></tr>';
    return;
  }
  // 最新的显示在最上方
  tbody.innerHTML = items.slice().reverse().map((e) => `
    <tr>
      <td><small>${escapeHtml(e.time || '-')}</small></td>
      <td><span class="badge ${logLevelClass(e.level)}">${escapeHtml(e.level || '-')}</span></td>
      <td><small>${escapeHtml(e.source || '-')}</small></td>
      <td><pre class="log-msg">${escapeHtml(e.message || '')}</pre></td>
    </tr>
  `).join('');
}

// ===== 初始加载 =====

if (state.token) {
  $('connStatus').textContent = '准备中';
  loadAccounts();
}
