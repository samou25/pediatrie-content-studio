const DEFAULT_GH = {
  repo: 'samou25/pediatrie-content-studio',
  branch: 'main',
  token: ''
};

const STORAGE_KEYS = {
  settings: 'pcs_settings_v1',
  tasks: 'pcs_tasks_v1',
  postStatuses: 'pcs_post_statuses_v1',
  gh: 'pcs_gh_v1'
};

const state = {
  settings: {},
  tasks: [],
  posts: [],
  trends: { updated_at: '', items: [] },
  filter: 'all',
  search: '',
  gh: { ...DEFAULT_GH }
};

function loadLocal(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function saveLocal(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {}
}

function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.remove('show'), 2600);
}

function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function freqLabel(freq) {
  return {
    daily: 'يومياً',
    '3x_week': '3 مرات أسبوعياً',
    weekly: 'أسبوعياً'
  }[freq] || freq;
}

function mediaLabel(type) {
  return {
    image: 'صورة إنفوجرافيك',
    video: 'فيديو ريلز',
    text: 'نص فقط'
  }[type] || type;
}

function statusMeta(status) {
  return {
    ready: { label: 'جاهز للمراجعة', cls: 'status-ready' },
    approved: { label: 'معتمد للنشر', cls: 'status-approved' },
    published: { label: 'تم النشر يدوياً', cls: 'status-published' }
  }[status] || { label: 'جاهز للمراجعة', cls: 'status-ready' };
}

async function fetchJson(path, fallback) {
  try {
    const res = await fetch(`${path}?t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) return fallback;
    return await res.json();
  } catch {
    return fallback;
  }
}

async function loadData(forceRemote = false) {
  state.gh = { ...DEFAULT_GH, ...loadLocal(STORAGE_KEYS.gh, {}) };

  const [remoteSettings, remoteTasks, remotePosts, remoteTrends] = await Promise.all([
    fetchJson('data/settings.json', {}),
    fetchJson('data/tasks.json', []),
    fetchJson('data/posts.json', []),
    fetchJson('data/trends.json', { updated_at: '', items: [] })
  ]);

  const localSettings = loadLocal(STORAGE_KEYS.settings, null);
  const localTasks = loadLocal(STORAGE_KEYS.tasks, null);
  const statusOverrides = loadLocal(STORAGE_KEYS.postStatuses, {});

  state.settings = forceRemote || !localSettings ? remoteSettings : { ...remoteSettings, ...localSettings };
  state.tasks = forceRemote || !localTasks ? remoteTasks : localTasks;
  state.posts = (Array.isArray(remotePosts) ? remotePosts : []).map((p) => ({
    ...p,
    status: statusOverrides[p.id] || p.status || 'ready'
  }));
  state.trends = remoteTrends || { updated_at: '', items: [] };

  applyThemeColor(state.settings.brand_color || '#0D6E6E');
  renderAll();
}

function applyThemeColor(color) {
  if (!color) return;
  document.documentElement.style.setProperty('--primary', color);
}

function renderAll() {
  renderHeader();
  renderHome();
  renderLibrary();
  renderTasks();
  renderSettings();
}

function renderHeader() {
  const clinic = state.settings.clinic_name || 'استوديو طب الأطفال';
  document.getElementById('headerClinicName').textContent = clinic;
  const handle = state.settings.handle ? `${state.settings.handle} · ` : '';
  document.getElementById('headerSubtitle').textContent = `${handle}نشر يدوي · جدولة مجانية`;

  const driveLink = document.getElementById('driveQuickLink');
  if (state.settings.drive_folder_url) {
    driveLink.href = state.settings.drive_folder_url;
  }
}

function renderHome() {
  const readyCount = state.posts.filter((p) => p.status === 'ready').length;
  const pubCount = state.posts.filter((p) => p.status === 'published').length;
  const activeTasks = state.tasks.filter((t) => t.enabled).length;
  const trendsCount = (state.trends.items || []).length;

  document.getElementById('statReady').textContent = readyCount;
  document.getElementById('statTasks').textContent = activeTasks;
  document.getElementById('statPublished').textContent = pubCount;
  document.getElementById('statTrends').textContent = trendsCount;

  const latestContainer = document.getElementById('homeLatestPost');
  const latest = state.posts[0];
  if (!latest) {
    latestContainer.innerHTML = `<div class="empty-state">لا توجد منشورات بعد. شغّل مهمة مجدولة من GitHub Actions أو انتظر الموعد المجدول.</div>`;
  } else {
    latestContainer.innerHTML = buildPostCardHtml(latest, true);
  }

  const updatedEl = document.getElementById('trendsUpdatedAt');
  updatedEl.textContent = state.trends.updated_at ? `آخر تحديث: ${state.trends.updated_at.slice(0, 10)}` : '';

  const trendsList = document.getElementById('trendsList');
  const items = (state.trends.items || []).slice(0, 5);
  if (!items.length) {
    trendsList.innerHTML = `<div class="empty-state">لم تُرصَد ترندات بعد.</div>`;
  } else {
    trendsList.innerHTML = items
      .map(
        (t) => `
      <div class="trend-item">
        <div class="trend-dot"></div>
        <div style="flex:1;min-width:0">
          <h4>${escapeHtml(t.title)}</h4>
          <span>${escapeHtml(t.source || 'مصدر طبي')}${t.date ? ' · ' + escapeHtml(t.date.slice(0, 10)) : ''}</span>
        </div>
        ${t.url ? `<a class="btn btn-sm btn-secondary" href="${escapeHtml(t.url)}" target="_blank" rel="noopener">المصدر</a>` : ''}
      </div>`
      )
      .join('');
  }
}

function buildPostCardHtml(post, compact = false) {
  const meta = statusMeta(post.status);
  const fullText = [post.caption, post.hashtags].filter(Boolean).join('\n\n');
  let mediaHtml = '';

  if (post.media_type === 'video' && post.media_path) {
    mediaHtml = `
      <div class="post-media" data-preview-id="${escapeHtml(post.id)}">
        <video src="${escapeHtml(post.media_path)}" controls playsinline preload="metadata"></video>
        <span class="media-tag">🎬 فيديو ريلز</span>
      </div>`;
  } else if (post.media_path) {
    mediaHtml = `
      <div class="post-media" data-preview-id="${escapeHtml(post.id)}">
        <img src="${escapeHtml(post.media_path)}" alt="${escapeHtml(post.title)}" loading="lazy" />
        <span class="media-tag">🖼 بطاقة جاهزة</span>
      </div>`;
  }

  return `
    <article class="post-card" data-post-id="${escapeHtml(post.id)}">
      ${mediaHtml}
      <div class="post-body">
        <div class="post-meta">
          <span class="status-badge ${meta.cls}">${meta.label}</span>
          <span class="muted-small">${escapeHtml(post.date || '')}${post.category ? ' · ' + escapeHtml(post.category) : ''}</span>
        </div>
        <h3 class="post-title">${escapeHtml(post.title)}</h3>
        <div class="post-caption">${escapeHtml(post.caption)}</div>
        ${post.hashtags && !compact ? `<div class="post-hashtags">${escapeHtml(post.hashtags)}</div>` : ''}
        ${post.source_url && !compact ? `<div class="post-source">المصدر: <a href="${escapeHtml(post.source_url)}" target="_blank" rel="noopener">${escapeHtml(post.source_name || 'رابط المرجع')}</a></div>` : ''}
        <div class="post-actions">
          <button class="btn btn-sm btn-primary" data-copy-text="${escapeHtml(fullText)}">نسخ النص</button>
          ${post.media_path ? `<a class="btn btn-sm btn-secondary" href="${escapeHtml(post.media_path)}" download>تحميل ${post.media_type === 'video' ? 'الفيديو' : 'الصورة'}</a>` : ''}
          ${post.status !== 'approved' && post.status !== 'published' ? `<button class="btn btn-sm btn-secondary" data-set-status="approved" data-post-id="${escapeHtml(post.id)}">اعتماد</button>` : ''}
          ${post.status !== 'published' ? `<button class="btn btn-sm btn-success" data-set-status="published" data-post-id="${escapeHtml(post.id)}">تم النشر ✓</button>` : `<button class="btn btn-sm btn-secondary" data-set-status="ready" data-post-id="${escapeHtml(post.id)}">إعادة للمراجعة</button>`}
        </div>
      </div>
    </article>`;
}

function renderLibrary() {
  const list = document.getElementById('postsList');
  const q = state.search.trim().toLowerCase();

  const filtered = state.posts.filter((p) => {
    const matchFilter =
      state.filter === 'all' ||
      p.status === state.filter ||
      p.media_type === state.filter;
    const matchSearch =
      !q ||
      (p.title || '').toLowerCase().includes(q) ||
      (p.caption || '').toLowerCase().includes(q) ||
      (p.category || '').toLowerCase().includes(q);
    return matchFilter && matchSearch;
  });

  if (!filtered.length) {
    list.innerHTML = `<div class="empty-state">لا توجد منشورات تطابق الفلتر الحالي.</div>`;
    return;
  }

  list.innerHTML = filtered.map((p) => buildPostCardHtml(p, false)).join('');
}

function renderTasks() {
  const list = document.getElementById('tasksList');
  if (!state.tasks.length) {
    list.innerHTML = `<div class="empty-state">لا توجد مهام مجدولة بعد. أضف أول مهمة من الزر بالأعلى.</div>`;
    return;
  }

  list.innerHTML = state.tasks
    .map(
      (t) => `
    <div class="task-card ${t.enabled ? '' : 'disabled'}" data-task-id="${escapeHtml(t.id)}">
      <div class="task-top">
        <div>
          <div class="task-title">${escapeHtml(t.title)}</div>
          <div class="muted-small">البحث: ${escapeHtml(t.query)}</div>
        </div>
        <label class="switch" title="تفعيل/تعطيل المهمة">
          <input type="checkbox" ${t.enabled ? 'checked' : ''} data-toggle-task="${escapeHtml(t.id)}" />
          <span class="slider"></span>
        </label>
      </div>
      <div class="task-tags">
        <span class="tag tag-teal">${escapeHtml(freqLabel(t.frequency))} · ${escapeHtml(t.time || '09:00')}</span>
        <span class="tag">${escapeHtml(mediaLabel(t.media_type))}</span>
        <span class="tag">${escapeHtml(t.age_group || 'جميع الأعمار')}</span>
      </div>
      <div class="post-actions">
        <button class="btn btn-sm btn-secondary" data-edit-task="${escapeHtml(t.id)}">تعديل</button>
        <button class="btn btn-sm btn-danger" data-delete-task="${escapeHtml(t.id)}">حذف</button>
      </div>
    </div>`
    )
    .join('');
}

function renderSettings() {
  const s = state.settings;
  document.getElementById('setClinicName').value = s.clinic_name || '';
  document.getElementById('setHandle').value = s.handle || '';
  document.getElementById('setDoctorName').value = s.doctor_name || '';
  document.getElementById('setDoctorSpecialty').value = s.doctor_specialty || '';
  document.getElementById('setDoctorMission').value = s.doctor_mission || '';
  document.getElementById('setVoice').value = s.voice || 'ar-EG-SalmaNeural';
  document.getElementById('setTone').value = s.tone || 'عربية فصحى مبسطة وودودة';
  document.getElementById('setColor').value = s.brand_color || '#0D6E6E';
  document.getElementById('setCta').value = s.cta || '';
  document.getElementById('setHashtags').value = s.hashtags || '';
  document.getElementById('setDriveUrl').value = s.drive_folder_url || '';

  document.getElementById('ghRepo').value = state.gh.repo || DEFAULT_GH.repo;
  document.getElementById('ghBranch').value = state.gh.branch || DEFAULT_GH.branch;
  document.getElementById('ghToken').value = state.gh.token || '';
}

function switchTab(tabName) {
  document.querySelectorAll('.view').forEach((v) => v.classList.remove('active'));
  document.getElementById(`view-${tabName}`)?.classList.add('active');

  document.querySelectorAll('.nav-item').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.tab === tabName);
  });
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function openModal(id) {
  document.getElementById(id)?.classList.remove('hidden');
}

function closeModal(id) {
  document.getElementById(id)?.classList.add('hidden');
}

function downloadJsonFile(filename, data) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

async function githubPutFile(path, contentObj, commitMessage) {
  const { repo, branch, token } = state.gh;
  if (!token) {
    showToast('أضف GitHub Token في الإعدادات أولاً للمزامنة المباشرة');
    switchTab('settings');
    return false;
  }

  const apiBase = `https://api.github.com/repos/${repo}/contents/${path}`;
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: 'application/vnd.github+json',
    'Content-Type': 'application/json'
  };

  let sha = undefined;
  const existing = await fetch(`${apiBase}?ref=${encodeURIComponent(branch)}`, { headers });
  if (existing.ok) {
    const meta = await existing.json();
    sha = meta.sha;
  }

  const rawJson = JSON.stringify(contentObj, null, 2);
  const encoded = btoa(unescape(encodeURIComponent(rawJson)));

  const res = await fetch(apiBase, {
    method: 'PUT',
    headers,
    body: JSON.stringify({
      message: commitMessage,
      content: encoded,
      branch,
      ...(sha ? { sha } : {})
    })
  });

  if (!res.ok) {
    const err = await res.text();
    console.error('GitHub PUT failed:', err);
    showToast('تعذّرت المزامنة مع GitHub. تأكد من صلاحيات الرمز.');
    return false;
  }
  showToast('تمت المزامنة مع GitHub بنجاح ✓');
  return true;
}

async function triggerWorkflowRun() {
  const { repo, branch, token } = state.gh;
  if (!token) {
    window.open(`https://github.com/${repo}/actions`, '_blank', 'noopener');
    showToast('فُتحت صفحة GitHub Actions لتشغيل المهمة يدوياً');
    return;
  }

  const res = await fetch(
    `https://api.github.com/repos/${repo}/actions/workflows/generate_content.yml/dispatches`,
    {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/vnd.github+json',
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({ ref: branch })
    }
  );

  if (res.ok || res.status === 204) {
    showToast('بدأ تشغيل المهمة الآن! سيظهر المنشور خلال دقيقة-دقيقتين.');
  } else {
    window.open(`https://github.com/${repo}/actions`, '_blank', 'noopener');
    showToast('تعذّر التشغيل عبر API؛ فُتحت صفحة Actions.');
  }
}

function openTaskEditor(task = null) {
  document.getElementById('taskModalTitle').textContent = task ? 'تعديل المهمة' : 'مهمة مجدولة جديدة';
  document.getElementById('taskId').value = task?.id || '';
  document.getElementById('taskTitle').value = task?.title || '';
  document.getElementById('taskQuery').value = task?.query || '';
  document.getElementById('taskFrequency').value = task?.frequency || 'daily';
  document.getElementById('taskTime').value = task?.time || '09:00';
  document.getElementById('taskMedia').value = task?.media_type || 'image';
  document.getElementById('taskAge').value = task?.age_group || 'حديثي الولادة (0-12 شهراً)';
  openModal('taskModal');
}

function bindEvents() {
  document.querySelectorAll('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  document.body.addEventListener('click', async (e) => {
    const goTab = e.target.closest('[data-go-tab]');
    if (goTab) {
      switchTab(goTab.dataset.goTab);
      return;
    }

    const closeBtn = e.target.closest('[data-close-modal]');
    if (closeBtn) {
      closeModal(closeBtn.dataset.closeModal);
      return;
    }

    const copyBtn = e.target.closest('[data-copy-text]');
    if (copyBtn) {
      const text = copyBtn.dataset.copyText;
      try {
        await navigator.clipboard.writeText(text);
        showToast('تم نسخ المنشور مع الهاشتاغات ✓');
      } catch {
        const ta = document.createElement('textarea');
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
        showToast('تم نسخ النص ✓');
      }
      return;
    }

    const statusBtn = e.target.closest('[data-set-status]');
    if (statusBtn) {
      const postId = statusBtn.dataset.postId;
      const newStatus = statusBtn.dataset.setStatus;
      const overrides = loadLocal(STORAGE_KEYS.postStatuses, {});
      overrides[postId] = newStatus;
      saveLocal(STORAGE_KEYS.postStatuses, overrides);
      const post = state.posts.find((p) => p.id === postId);
      if (post) post.status = newStatus;
      renderHome();
      renderLibrary();
      showToast('تم تحديث حالة المنشور ✓');
      return;
    }

    const preview = e.target.closest('[data-preview-id]');
    if (preview && !e.target.closest('video')) {
      const post = state.posts.find((p) => p.id === preview.dataset.previewId);
      if (!post || !post.media_path) return;
      document.getElementById('mediaModalTitle').textContent = post.title;
      const body = document.getElementById('mediaModalBody');
      if (post.media_type === 'video') {
        body.innerHTML = `<video src="${escapeHtml(post.media_path)}" controls autoplay playsinline></video>`;
      } else {
        body.innerHTML = `<img src="${escapeHtml(post.media_path)}" alt="${escapeHtml(post.title)}" />`;
      }
      document.getElementById('mediaDownloadLink').href = post.media_path;
      openModal('mediaModal');
      return;
    }

    const editBtn = e.target.closest('[data-edit-task]');
    if (editBtn) {
      const task = state.tasks.find((t) => t.id === editBtn.dataset.editTask);
      if (task) openTaskEditor(task);
      return;
    }

    const delBtn = e.target.closest('[data-delete-task]');
    if (delBtn) {
      state.tasks = state.tasks.filter((t) => t.id !== delBtn.dataset.deleteTask);
      saveLocal(STORAGE_KEYS.tasks, state.tasks);
      renderTasks();
      renderHome();
      showToast('تم حذف المهمة');
    }
  });

  document.body.addEventListener('change', (e) => {
    const toggle = e.target.closest('[data-toggle-task]');
    if (toggle) {
      const task = state.tasks.find((t) => t.id === toggle.dataset.toggleTask);
      if (task) {
        task.enabled = toggle.checked;
        saveLocal(STORAGE_KEYS.tasks, state.tasks);
        renderTasks();
        renderHome();
        showToast(task.enabled ? 'تم تفعيل المهمة' : 'تم إيقاف المهمة مؤقتاً');
      }
    }
  });

  document.getElementById('libraryFilters').addEventListener('click', (e) => {
    const pill = e.target.closest('.pill');
    if (!pill) return;
    document.querySelectorAll('#libraryFilters .pill').forEach((p) => p.classList.remove('active'));
    pill.classList.add('active');
    state.filter = pill.dataset.filter;
    renderLibrary();
  });

  document.getElementById('librarySearch').addEventListener('input', (e) => {
    state.search = e.target.value;
    renderLibrary();
  });

  document.getElementById('refreshBtn').addEventListener('click', async () => {
    await loadData(true);
    showToast('تم تحديث البيانات من المستودع ✓');
  });

  document.getElementById('triggerRunHomeBtn').addEventListener('click', triggerWorkflowRun);
  document.getElementById('addTaskBtn').addEventListener('click', () => openTaskEditor(null));
  document.getElementById('downloadTasksBtn').addEventListener('click', () => {
    downloadJsonFile('tasks.json', state.tasks);
    showToast('تم تحميل tasks.json');
  });
  document.getElementById('pushTasksBtn').addEventListener('click', () => {
    githubPutFile('data/tasks.json', state.tasks, 'chore: update scheduled tasks from PWA');
  });

  document.getElementById('taskForm').addEventListener('submit', (e) => {
    e.preventDefault();
    const id = document.getElementById('taskId').value || `task-${Date.now()}`;
    const payload = {
      id,
      title: document.getElementById('taskTitle').value.trim(),
      query: document.getElementById('taskQuery').value.trim(),
      frequency: document.getElementById('taskFrequency').value,
      time: document.getElementById('taskTime').value || '09:00',
      media_type: document.getElementById('taskMedia').value,
      age_group: document.getElementById('taskAge').value,
      enabled: true
    };
    const idx = state.tasks.findIndex((t) => t.id === id);
    if (idx >= 0) {
      payload.enabled = state.tasks[idx].enabled;
      state.tasks[idx] = payload;
    } else {
      state.tasks.unshift(payload);
    }
    saveLocal(STORAGE_KEYS.tasks, state.tasks);
    closeModal('taskModal');
    renderTasks();
    renderHome();
    showToast('تم حفظ المهمة محلياً ✓');
  });

  document.getElementById('settingsForm').addEventListener('submit', (e) => {
    e.preventDefault();
    state.settings = {
      ...state.settings,
      clinic_name: document.getElementById('setClinicName').value.trim(),
      handle: document.getElementById('setHandle').value.trim(),
      doctor_name: document.getElementById('setDoctorName').value.trim(),
      doctor_specialty: document.getElementById('setDoctorSpecialty').value.trim(),
      doctor_mission: document.getElementById('setDoctorMission').value.trim(),
      voice: document.getElementById('setVoice').value,
      tone: document.getElementById('setTone').value,
      brand_color: document.getElementById('setColor').value,
      cta: document.getElementById('setCta').value.trim(),
      hashtags: document.getElementById('setHashtags').value.trim(),
      drive_folder_url: document.getElementById('setDriveUrl').value.trim()
    };
    saveLocal(STORAGE_KEYS.settings, state.settings);
    applyThemeColor(state.settings.brand_color);
    renderHeader();
    showToast('تم حفظ الإعدادات ✓');
  });

  document.getElementById('pushSettingsBtn').addEventListener('click', () => {
    githubPutFile('data/settings.json', state.settings, 'chore: update settings from PWA');
  });

  document.getElementById('saveGhBtn').addEventListener('click', () => {
    state.gh = {
      repo: document.getElementById('ghRepo').value.trim() || DEFAULT_GH.repo,
      branch: document.getElementById('ghBranch').value.trim() || DEFAULT_GH.branch,
      token: document.getElementById('ghToken').value.trim()
    };
    saveLocal(STORAGE_KEYS.gh, state.gh);
    showToast('تم حفظ ربط GitHub محلياً على هاتفك ✓');
  });
}

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {});
  });
}

bindEvents();
loadData();
