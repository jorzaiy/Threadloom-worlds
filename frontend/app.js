const messagesEl = document.getElementById('messages');
const stateSectionEl = document.getElementById('stateSection');
const stateViewEl = document.getElementById('stateView');
const editStateBtn = document.getElementById('editStateBtn');
const stateEditForm = document.getElementById('stateEditForm');
const cancelStateEditBtn = document.getElementById('cancelStateEditBtn');
const turnSummaryProgressBadge = document.getElementById('turnSummaryProgressBadge');
const turnSummariesList = document.getElementById('turnSummariesList');
const bigSummaryProgressBadge = document.getElementById('bigSummaryProgressBadge');
const bigSummariesList = document.getElementById('bigSummariesList');
const superSummariesList = document.getElementById('superSummariesList');
let memoryPollInterval = null;
const composer = document.getElementById('composer');
const input = document.getElementById('input');
const regenerateBtn = document.getElementById('regenerateBtn');
const floatingPill = document.getElementById('floatingPill');
const floatingPillText = document.getElementById('floatingPillText');
const sendDot = document.getElementById('sendDot');
const topbarContext = document.getElementById('topbarContext');
const topbarSessionMenu = document.getElementById('topbarSessionMenu');
const brandSettingsTrigger = document.getElementById('brandSettingsTrigger');
const debugFloatPanel = document.getElementById('debugFloatPanel');
const debugBackdrop = document.getElementById('debugBackdrop');
const debugCloseBtn = document.getElementById('debugCloseBtn');
const debugToggleBtn = document.getElementById('debugToggleBtn');
const sessionAuditBtn = document.getElementById('sessionAuditBtn');
const sessionAuditNote = document.getElementById('sessionAuditNote');
const sessionAuditResult = document.getElementById('sessionAuditResult');
const settingsBtn = document.getElementById('settingsBtn');
const settingsPanel = document.getElementById('settingsPanel');
const settingsBackdrop = document.getElementById('settingsBackdrop');
const settingsCloseBtn = document.getElementById('settingsCloseBtn');
const characterScopeEl = document.getElementById('characterScope');
const characterSelectEl = document.getElementById('characterSelect');
const settingsCharacterSelectEl = document.getElementById('settingsCharacterSelect');
const characterSubtitleEl = document.getElementById('characterSubtitle');
const characterCoverEl = document.getElementById('characterCover');
const characterCoverFallbackEl = document.getElementById('characterCoverFallback');
const sessionDockPanel = document.getElementById('sessionDockPanel');
const sessionDockList = document.getElementById('sessionDockList');
const mobileSessionMenu = document.getElementById('mobileSessionMenu');
const mobileSessionToggle = document.getElementById('mobileSessionToggle');
const mobileSessionPanel = document.getElementById('mobileSessionPanel');
const mobileSessionList = document.getElementById('mobileSessionList');
const historyToolbar = document.getElementById('historyToolbar');
const loadEarlierBtn = document.getElementById('loadEarlierBtn');
const saveModelConfigBtn = document.getElementById('saveModelConfigBtn');
const narratorModelSelect = document.getElementById('narratorModelSelect');
const stateKeeperModelSelect = document.getElementById('stateKeeperModelSelect');
const narratorPresetSelect = document.getElementById('narratorPresetSelect');
const editNarratorPresetBtn = document.getElementById('editNarratorPresetBtn');
const deleteNarratorPresetBtn = document.getElementById('deleteNarratorPresetBtn');
const siteBaseUrlInput = document.getElementById('siteBaseUrlInput');
const siteApiTypeSelect = document.getElementById('siteApiTypeSelect');
const siteApiKeyInput = document.getElementById('siteApiKeyInput');
const saveSiteConfigBtn = document.getElementById('saveSiteConfigBtn');
const discoverSiteModelsBtn = document.getElementById('discoverSiteModelsBtn');
const siteStatusNote = document.getElementById('siteStatusNote');
const modelConfigNote = document.getElementById('modelConfigNote');
const userAvatarFileInput = document.getElementById('userAvatarFileInput');
const editBaseUserProfileBtn = document.getElementById('editBaseUserProfileBtn');
const editCharacterProfileOverrideBtn = document.getElementById('editCharacterProfileOverrideBtn');
const uploadUserAvatarBtn = document.getElementById('uploadUserAvatarBtn');
const deleteUserAvatarBtn = document.getElementById('deleteUserAvatarBtn');
const userProfileNote = document.getElementById('userProfileNote');
const charWizardStep1 = document.getElementById('charWizardStep1');
const charWizardStep2 = document.getElementById('charWizardStep2');
const charWizardStep3 = document.getElementById('charWizardStep3');
const charWizardStartBtn = document.getElementById('charWizardStartBtn');
const charWizardCancelBtn = document.getElementById('charWizardCancelBtn');
const characterImportFileInput = document.getElementById('characterImportFileInput');
const characterImportNameInput = document.getElementById('characterImportNameInput');
const importCharacterBtn = document.getElementById('importCharacterBtn');
const characterImportNote = document.getElementById('characterImportNote');
const characterManageNote = document.getElementById('characterManageNote');
const characterManageGrid = document.getElementById('characterManageGrid');
const characterProfileDraftPanel = document.getElementById('characterProfileDraftPanel');
const characterProfileDraftInput = document.getElementById('characterProfileDraftInput');
const saveCharacterProfileDraftBtn = document.getElementById('saveCharacterProfileDraftBtn');
const skipCharacterProfileDraftBtn = document.getElementById('skipCharacterProfileDraftBtn');
const characterProfileDraftNote = document.getElementById('characterProfileDraftNote');
const settingsSessionList = document.getElementById('settingsSessionList');
const settingsSessionNote = document.getElementById('settingsSessionNote');
const chatWizardStep1 = document.getElementById('chatWizardStep1');
const chatWizardStep2 = document.getElementById('chatWizardStep2');
const chatWizardStep3 = document.getElementById('chatWizardStep3');
const chatWizardStartBtn = document.getElementById('chatWizardStartBtn');
const chatWizardCancelBtn = document.getElementById('chatWizardCancelBtn');
const chatWizardBackBtn = document.getElementById('chatWizardBackBtn');
const chatImportFileInput = document.getElementById('chatImportFileInput');
const chatImportPreviewBtn = document.getElementById('chatImportPreviewBtn');
const chatImportBtn = document.getElementById('chatImportBtn');
const chatImportPreview = document.getElementById('chatImportPreview');
const chatImportNote = document.getElementById('chatImportNote');
const profileEditorBackdrop = document.getElementById('profileEditorBackdrop');
const profileEditorPanel = document.getElementById('profileEditorPanel');
const profileEditorTitle = document.getElementById('profileEditorTitle');
const profileEditorLabel = document.getElementById('profileEditorLabel');
const profileEditorSourceInput = document.getElementById('profileEditorSourceInput');
const profileEditorInput = document.getElementById('profileEditorInput');
const profileEditorPreviewInput = document.getElementById('profileEditorPreviewInput');
const profileEditorNormalizeBtn = document.getElementById('profileEditorNormalizeBtn');
const profileEditorPreviewBtn = document.getElementById('profileEditorPreviewBtn');
const profileEditorSaveBtn = document.getElementById('profileEditorSaveBtn');
const profileEditorCancelBtn = document.getElementById('profileEditorCancelBtn');
const profileEditorCloseBtn = document.getElementById('profileEditorCloseBtn');
const profileEditorNote = document.getElementById('profileEditorNote');

let lastCharacterCard = null;
let shouldStickToBottom = true;
let pendingUserMessage = null;
let pendingClientTurnId = null;
let lastHistoryItems = [];
let historyHasMore = false;
let historyNextBefore = null;
let isLoadingEarlierHistory = false;
let historyRevealAllowed = false;
let currentSessionId = '';
let sessionItems = [];
let webConfig = {
  default_debug: false,
  history_page_size: 80,
  show_state_panel: true,
  show_debug_panel: false,
};
let coverLoadToken = 0;
let lastCharacterCoverUrl = null;
let siteApiTypes = [];
let siteConfig = {
  base_url: '',
  api: 'openai-completions',
  api_key_configured: false,
  api_key_masked: '',
  api_key_reference: null,
  status: 'invalid',
  status_label: '未配置',
  models: [],
};
let modelConfig = {
  active_preset: 'world-sim-core',
  presets: [],
  narrator: {
    model: '',
  },
  state_keeper: {
    model: '',
  },
};
let characterItems = [];
let userProfile = {};
let userProfileSourceText = '';
let userProfilePromptPreview = '';
let userAvatarUrl = null;
let currentCharacterProfileOverride = {};
let currentCharacterProfileOverrideSourceText = '';
let currentCharacterProfileOverridePromptPreview = '';
let profileEditorMode = '';
let presetEditorId = '';
let _chatImportContentB64 = null;

function hideCharacterProfileDraft() {
  if (charWizardStep3) charWizardStep3.hidden = true;
  if (charWizardStep2) charWizardStep2.hidden = true;
  if (charWizardStep1) charWizardStep1.hidden = false;
  if (characterProfileDraftPanel) characterProfileDraftPanel.hidden = false;
  if (characterProfileDraftInput) characterProfileDraftInput.value = '';
  if (characterProfileDraftNote) {
    characterProfileDraftNote.textContent = '';
    characterProfileDraftNote.dataset.kind = '';
  }
}

function showCharacterProfileDraft(draft) {
  if (!characterProfileDraftPanel || !characterProfileDraftInput) return;
  if (charWizardStep1) charWizardStep1.hidden = true;
  if (charWizardStep2) charWizardStep2.hidden = true;
  if (charWizardStep3) charWizardStep3.hidden = false;
  characterProfileDraftInput.value = JSON.stringify(draft || {}, null, 2);
  characterProfileDraftPanel.hidden = false;
  if (characterProfileDraftNote) {
    characterProfileDraftNote.textContent = '可直接保存，也可以按当前角色卡世界观略作修改后再保存。';
    characterProfileDraftNote.dataset.kind = 'info';
  }
}

async function saveCharacterProfileDraft() {
  const sourceInput = profileEditorMode === 'override' ? profileEditorInput : characterProfileDraftInput;
  if (!sourceInput) return;
  let override;
  try {
    override = JSON.parse(sourceInput.value || '{}');
  } catch (err) {
    const targetNote = profileEditorMode === 'override' ? profileEditorNote : characterProfileDraftNote;
    const message = `JSON 解析失败：${err.message}`;
    if (targetNote) {
      targetNote.textContent = message;
      targetNote.dataset.kind = 'error';
    }
    throw new Error(message);
  }
  const data = await apiJson('/api/characters/profile-override', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({override, source_text: profileEditorMode === 'override' ? (profileEditorSourceInput?.value || '') : ''}),
  });
  currentCharacterProfileOverride = data.override || currentCharacterProfileOverride;
  currentCharacterProfileOverrideSourceText = data.source_text || currentCharacterProfileOverrideSourceText;
  currentCharacterProfileOverridePromptPreview = data.prompt_preview || currentCharacterProfileOverridePromptPreview;
  renderCharacterCard(data.character_card || lastCharacterCard);
  if (characterProfileDraftNote) {
    characterProfileDraftNote.textContent = '角色卡主角设定已保存并应用。';
    characterProfileDraftNote.dataset.kind = 'ok';
  }
}

function applyWebConfig(nextConfig = {}) {
  webConfig = {
    ...webConfig,
    ...nextConfig,
  };
}

function openSettings(tab) {
  if (!settingsPanel || !settingsBackdrop) return;
  settingsPanel.dataset.open = 'true';
  settingsPanel.setAttribute('aria-hidden', 'false');
  settingsBackdrop.hidden = false;
  settingsBtn?.setAttribute('aria-expanded', 'true');
  if (brandSettingsTrigger) brandSettingsTrigger.style.opacity = '0';
  if (brandSettingsTrigger) brandSettingsTrigger.style.pointerEvents = 'none';
  if (tab) switchSettingsTab(tab);
}

function closeSettings() {
  if (!settingsPanel || !settingsBackdrop) return;
  settingsPanel.dataset.open = 'false';
  settingsPanel.setAttribute('aria-hidden', 'true');
  settingsBackdrop.hidden = true;
  settingsBtn?.setAttribute('aria-expanded', 'false');
  if (brandSettingsTrigger) brandSettingsTrigger.style.opacity = '1';
  if (brandSettingsTrigger) brandSettingsTrigger.style.pointerEvents = 'auto';
}

function switchSettingsTab(tabName) {
  const tabBtns = document.querySelectorAll('.settings-tabs .settings-tab-btn');
  const tabPanels = document.querySelectorAll('.settings-tab-panel');
  tabBtns.forEach((b) => {
    b.setAttribute('aria-selected', String(b.dataset.tab === tabName));
  });
  tabPanels.forEach((p) => {
    p.dataset.active = String(p.dataset.tabPanel === tabName);
  });
}

function toggleSessionDock(forceOpen) {
  if (!sessionDockPanel) return;
  const isOpen = sessionDockPanel.getAttribute('aria-hidden') !== 'true';
  const nextOpen = typeof forceOpen === 'boolean' ? forceOpen : !isOpen;
  if (nextOpen && topbarSessionMenu?.dataset.suppressed === 'true') return;
  sessionDockPanel.setAttribute('aria-hidden', String(!nextOpen));
  topbarContext?.setAttribute('aria-expanded', String(nextOpen));
}

function toggleMobileSessionDock(forceOpen) {
  if (!mobileSessionPanel) return;
  const isOpen = mobileSessionPanel.getAttribute('aria-hidden') !== 'true';
  const nextOpen = typeof forceOpen === 'boolean' ? forceOpen : !isOpen;
  mobileSessionPanel.setAttribute('aria-hidden', String(!nextOpen));
  mobileSessionToggle?.setAttribute('aria-expanded', String(nextOpen));
}

function updateSessionIndicator() {
  topbarContext?.setAttribute('aria-label', `${currentUserDisplayName()} · ${currentCharacterDisplayName()} · ${currentSessionId || '未选择会话'}`);
}

function renderTopbarContext() {
  if (!topbarContext) return;
  topbarContext.textContent = `${currentUserDisplayName()} · ${currentCharacterDisplayName()}`;
}

function updateHistoryToolbarVisibility() {
  const nearTop = messagesEl ? messagesEl.scrollTop <= 24 : false;
  if (historyToolbar) {
    historyToolbar.hidden = !(historyHasMore && historyRevealAllowed && nearTop && !shouldStickToBottom);
  }
}

function sessionId() {
  return currentSessionId.trim();
}

function fallbackSessionId() {
  const user = (lastCharacterCard?.user_id || 'default_user').trim() || 'default_user';
  const character = (lastCharacterCard?.character_id || lastCharacterCard?.name || 'story').trim() || 'story';
  const safeUser = user.replace(/[^0-9A-Za-z_\-\u4e00-\u9fff]/g, '-');
  const safeCharacter = character.replace(/[^0-9A-Za-z_\-\u4e00-\u9fff]/g, '-');
  return `${safeCharacter}-${safeUser}`.slice(0, 100) || 'story-live';
}

function topSessions(items, { activeLimit = 5 } = {}) {
  const active = (items || [])
    .filter(item => !item.replay)
    .sort((a, b) => {
      const messageGap = (b.last_message_ts || 0) - (a.last_message_ts || 0);
      if (messageGap !== 0) return messageGap;
      return (b.updated_at_ns || 0) - (a.updated_at_ns || 0);
    })
    .slice(0, activeLimit);
  return { active };
}

function setStatus(text, kind = 'info') {
  if (floatingPillText) {
    floatingPillText.textContent = text;
  }
  
  if (floatingPill) {
    floatingPill.hidden = false;
    floatingPill.classList.remove('fading');
    // trigger reflow
    void floatingPill.offsetWidth;
    floatingPill.classList.add('visible');
    
    if (floatingPill._fadeTimer) clearTimeout(floatingPill._fadeTimer);
    if (floatingPill._hideTimer) clearTimeout(floatingPill._hideTimer);
    
    if (kind === 'ok' || text === '就绪') {
      floatingPill._fadeTimer = setTimeout(() => {
        floatingPill.classList.remove('visible');
        floatingPill.classList.add('fading');
        floatingPill._hideTimer = setTimeout(() => {
          floatingPill.hidden = true;
          floatingPillText.textContent = '';
        }, 300);
      }, 3000);
    }
  }

  if (sendDot) {
    if (kind === 'working') {
      sendDot.dataset.status = 'generating';
    } else if (kind === 'error') {
      sendDot.dataset.status = 'error';
    } else {
      sendDot.dataset.status = 'ready';
    }
  }
}

function renderCharacterCard(card) {
  const incomingCard = (card && typeof card === 'object') ? card : null;
  if (incomingCard && (incomingCard.name || incomingCard.title || incomingCard.cover_url || incomingCard.subtitle || incomingCard.summary)) {
    const sameCard = lastCharacterCard
      && incomingCard.user_id === lastCharacterCard.user_id
      && incomingCard.character_id === lastCharacterCard.character_id;
    lastCharacterCard = sameCard ? {...lastCharacterCard, ...incomingCard} : {...incomingCard};
  }
  const effectiveCard = lastCharacterCard || incomingCard;
  const name = effectiveCard?.name || effectiveCard?.title || '未命名角色卡';
  const subtitle = effectiveCard?.subtitle || effectiveCard?.summary || '待加载';
  const userId = effectiveCard?.user_id || 'default_user';

  if (characterSubtitleEl) characterSubtitleEl.textContent = subtitle;
  if (characterScopeEl) {
    characterScopeEl.textContent = `${userId} / ${name}`;
  }

  const initials = (name || 'TL').trim().slice(0, 2);
  if (characterCoverFallbackEl) {
    characterCoverFallbackEl.textContent = initials;
  }

  if (characterCoverEl) {
    if (effectiveCard?.cover_url) {
      const nextCoverUrl = effectiveCard.cover_url;
      if (nextCoverUrl === lastCharacterCoverUrl && characterCoverEl.dataset.loaded === 'true') {
        characterCoverEl.hidden = false;
        if (characterCoverFallbackEl) characterCoverFallbackEl.hidden = true;
        return;
      }
      const token = ++coverLoadToken;
      lastCharacterCoverUrl = nextCoverUrl;
      if (!characterCoverEl.dataset.loaded) {
        characterCoverEl.hidden = true;
        if (characterCoverFallbackEl) characterCoverFallbackEl.hidden = false;
      }
      characterCoverEl.onload = () => {
        if (token !== coverLoadToken) return;
        characterCoverEl.dataset.loaded = 'true';
        characterCoverEl.hidden = false;
        if (characterCoverFallbackEl) characterCoverFallbackEl.hidden = true;
      };
      characterCoverEl.onerror = () => {
        if (token !== coverLoadToken) return;
        characterCoverEl.dataset.loaded = '';
        characterCoverEl.hidden = true;
        lastCharacterCoverUrl = null;
        if (characterCoverFallbackEl) characterCoverFallbackEl.hidden = false;
      };
      if (characterCoverEl.getAttribute('src') !== nextCoverUrl) {
        characterCoverEl.src = nextCoverUrl;
      }
    } else {
      characterCoverEl.dataset.loaded = '';
      characterCoverEl.hidden = true;
      lastCharacterCoverUrl = null;
      if (characterCoverFallbackEl) characterCoverFallbackEl.hidden = false;
    }
  }
  renderTopbarContext();
}

function renderCharacterSelect() {
  const items = characterItems.map(item => ({value: item.character_id, label: item.name || item.character_id}));
  const selected = lastCharacterCard?.character_id || '';
  if (characterSelectEl) {
    setSelectOptions(characterSelectEl, items, selected, item => item.label);
  }
  if (settingsCharacterSelectEl) {
    setSelectOptions(settingsCharacterSelectEl, items, selected, item => item.label);
  }
  renderCharacterManageGrid();
}

function resetSidePanels() {
  renderDebug(null);
}

function setSelectOptions(selectEl, items, selectedValue, formatter) {
  if (!selectEl) return;
  selectEl.innerHTML = '';
  for (const item of items) {
    const option = document.createElement('option');
    option.value = item.value;
    option.textContent = formatter(item);
    if (option.value === selectedValue) {
      option.selected = true;
    }
    selectEl.appendChild(option);
  }
  if (!selectEl.value && selectEl.options.length > 0) {
    selectEl.selectedIndex = 0;
  }
}

function currentSiteModelChoices() {
  return (siteConfig.models || []).map(item => ({value: item.id, label: item.name || item.id}));
}

function renderSiteConfig() {
  siteBaseUrlInput.value = siteConfig.base_url || '';
  setSelectOptions(
    siteApiTypeSelect,
    siteApiTypes.map(item => ({value: item.value, label: item.label})),
    siteConfig.api,
    item => item.label,
  );
  siteApiKeyInput.value = '';
  if (siteStatusNote) {
    siteStatusNote.textContent = siteConfig.status_label || '未配置';
    siteStatusNote.dataset.kind = siteConfig.status === 'ready' ? 'ok' : (siteConfig.status === 'invalid' ? 'error' : '');
  }
}

function renderModelConfig() {
  const models = currentSiteModelChoices();
  const presets = (modelConfig.presets || []).map(item => ({
    value: item.id,
    label: item.id,
  }));
  const summarizerModel = modelConfig.summarizer?.model || modelConfig.state_keeper?.model;
  setSelectOptions(narratorModelSelect, models, modelConfig.narrator?.model, item => item.label);
  setSelectOptions(stateKeeperModelSelect, models, summarizerModel, item => item.label);
  setSelectOptions(narratorPresetSelect, presets, modelConfig.active_preset, item => item.label);
  if (modelConfigNote && !modelConfigNote.dataset.kind) {
  }
}

function validateSiteDraft(draft) {
  if (!draft.baseUrl) return '站点 URL 不能为空';
  if (!/^https?:\/\//.test(draft.baseUrl)) return '站点 URL 必须以 http:// 或 https:// 开头';
  if (!draft.api) return 'API 类型不能为空';
  return '';
}

function validateRuntimeDraft(draft) {
  const available = new Set((siteConfig.models || []).map(item => item.id));
  const presetIds = new Set((modelConfig.presets || []).map(item => item.id));
  if (!draft.narrator.model) return '叙事模型不能为空';
  const summarizerChoice = draft.summarizer?.model || draft.state_keeper?.model;
  if (!summarizerChoice) return '总结模型不能为空';
  if (!draft.active_preset) return '叙事预设不能为空';
  if (available.size === 0) return '当前还没有模型列表，请先点击“获取模型”';
  if (!available.has(draft.narrator.model)) return '叙事模型不在当前站点模型列表中';
  if (!available.has(summarizerChoice)) return '总结模型不在当前站点模型列表中';
  if (presetIds.size > 0 && !presetIds.has(draft.active_preset)) return '叙事预设不存在';
  return '';
}

// 401 from these endpoints is a business-level credential error (wrong
// password, locked account, missing old password). The caller wants to
// surface backend's actual message — do NOT auto-clear token / hop to
// login screen.
const AUTH_BUSINESS_PATHS = new Set([
  '/api/auth/login',
  '/api/auth/change-password',
  '/api/multi-user',
]);

async function apiJson(url, options = {}) {
  if (options.body && !options.headers?.['Content-Type']) {
    options.headers = { ...options.headers, 'Content-Type': 'application/json' };
  }
  const token = getAuthToken();
  if (token) {
    options.headers = { ...options.headers, 'Authorization': `Bearer ${token}` };
  }
  const res = await fetch(url, options);
  let data = null;
  try { data = await res.json(); } catch (err) {
    throw new Error(`响应不是有效 JSON：${url} (${err?.message || err})`);
  }
  if (res.status === 401) {
    if (AUTH_BUSINESS_PATHS.has(url)) {
      // Pass the backend message through (e.g. "账户暂时锁定...").
      throw new Error(data?.error?.message || '认证失败');
    }
    clearAuthToken();
    clearClientUserState();
    showLoginScreen();
    throw new Error(data?.error?.message || '请先登录');
  }
  if (!res.ok) {
    const error = new Error(data?.error?.message || `request failed: ${url}`);
    error.status = res.status;
    error.data = data;
    throw error;
  }
  return data;
}

async function runStage(label, fn) {
  try {
    return await fn();
  } catch (err) {
    throw new Error(`${label}失败：${err?.message || err}`);
  }
}

async function loadSessions() {
  const data = await apiJson('/api/sessions');
  applyWebConfig(data.web || {});
  renderCharacterCard(data.character_card || lastCharacterCard);
  sessionItems = data.sessions || [];
  const availableIds = new Set(sessionItems.map(item => item.session_id));
  const recommended = data.default_session_id || topSessions(sessionItems)[0]?.session_id || '';
  if (currentSessionId && !availableIds.has(currentSessionId)) {
    currentSessionId = '';
  }
  if (!currentSessionId && recommended) {
    currentSessionId = recommended;
  }
  updateSessionIndicator();
  renderSessionDock();
}

async function loadCharacters() {
  const data = await apiJson('/api/characters');
  applyWebConfig(data.web || {});
  characterItems = data.characters || [];
  renderCharacterCard(data.character_card || lastCharacterCard);
  renderCharacterSelect();
}

function renderSessionLists() {
  renderSessionList(sessionDockList, { closeDockOnSelect: false, noteEl: null, activeLimit: 5 });
  renderSessionList(mobileSessionList, { closeDockOnSelect: true, noteEl: null, activeLimit: 5 });
  renderSessionList(settingsSessionList, { closeDockOnSelect: false, noteEl: settingsSessionNote, activeLimit: 20 });
}

function renderSessionDock() {
  renderSessionLists();
}

function renderSessionList(target, { closeDockOnSelect = false, noteEl = null, activeLimit = 5 } = {}) {
  if (!target) return;
  target.innerHTML = '';
  const { active } = topSessions(sessionItems, { activeLimit });

  function createSessionRow(item) {
    const row = document.createElement('div');
    row.className = 'session-dock-item';
    if (item.session_id === sessionId()) row.dataset.active = 'true';

    const openBtn = document.createElement('button');
    openBtn.type = 'button';
    openBtn.className = 'session-dock-open';
    openBtn.textContent = item.session_id;
    openBtn.addEventListener('click', async () => {
      currentSessionId = item.session_id;
      updateSessionIndicator();
      setStatus('切换会话中...', 'working');
      try {
        resetSidePanels();
        await loadHistory();
        await loadState();
        renderSessionLists();
        if (closeDockOnSelect) {
          toggleSessionDock(false);
          toggleMobileSessionDock(false);
        }
        if (noteEl) {
          noteEl.textContent = `已切换到：${item.session_id}`;
          noteEl.dataset.kind = 'ok';
        }
        setStatus('已切换', 'ok');
      } catch (err) {
        setStatus(`错误：${err.message}`, 'error');
        if (noteEl) {
          noteEl.textContent = err.message;
          noteEl.dataset.kind = 'error';
        }
      }
    });

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'session-dock-delete';
    deleteBtn.setAttribute('aria-label', `删除 ${item.session_id}`);
    deleteBtn.innerHTML = '<span class="material-symbols-outlined">skull</span>';
    deleteBtn.addEventListener('click', async () => {
      setStatus('删除会话中...', 'working');
      try {
        await deleteSession(item.session_id);
        renderSessionLists();
        if (noteEl) {
          noteEl.textContent = `已删除：${item.session_id}`;
          noteEl.dataset.kind = 'ok';
        }
        setStatus('会话已删除', 'ok');
      } catch (err) {
        setStatus(`错误：${err.message}`, 'error');
        if (noteEl) {
          noteEl.textContent = err.message;
          noteEl.dataset.kind = 'error';
        }
      }
    });

    row.appendChild(openBtn);
    row.appendChild(deleteBtn);
    return row;
  }

  for (const item of active) {
    target.appendChild(createSessionRow(item));
  }

  const newGameRow = document.createElement('div');
  newGameRow.className = 'session-dock-item session-dock-new';
  const newGameAction = document.createElement('button');
  newGameAction.type = 'button';
  newGameAction.className = 'session-dock-new-btn';
  newGameAction.textContent = `开始新游戏 (${lastCharacterCard?.user_id || 'default_user'} / ${lastCharacterCard?.name || '角色卡'})`;
  newGameAction.addEventListener('click', async () => {
    setStatus('新游戏初始化中...', 'working');
    try {
      await startNewGame();
      renderSessionLists();
      if (closeDockOnSelect) {
        toggleSessionDock(false);
        toggleMobileSessionDock(false);
      }
      if (noteEl) {
        noteEl.textContent = '新游戏已开始';
        noteEl.dataset.kind = 'ok';
      }
      setStatus('新游戏已开始', 'ok');
    } catch (err) {
      setStatus(`错误：${err.message}`, 'error');
      if (noteEl) {
        noteEl.textContent = err.message;
        noteEl.dataset.kind = 'error';
      }
    }
  });
  newGameRow.appendChild(newGameAction);
  target.appendChild(newGameRow);
}

async function loadSiteConfig() {
  const data = await apiJson('/api/site-config');
  siteConfig = {
    ...siteConfig,
    ...data,
  };
  siteApiTypes = data.supported_api_types || siteApiTypes;
  applyWebConfig(data.web || {});
  renderSiteConfig();
  renderModelConfig();
}

async function saveSiteConfig() {
  const draft = {
    baseUrl: siteBaseUrlInput.value.trim(),
    api: siteApiTypeSelect.value,
    replace_api_key: siteApiKeyInput.value.trim().length > 0,
    apiKey: siteApiKeyInput.value.trim(),
  };
  const validationError = validateSiteDraft(draft);
  if (validationError) {
    setStatus(`错误：${validationError}`, 'error');
    if (siteStatusNote) {
      siteStatusNote.textContent = validationError;
      siteStatusNote.dataset.kind = 'error';
    }
    return;
  }
  setStatus('保存站点中...', 'working');
  const data = await apiJson('/api/site-config', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(draft),
  });
  siteConfig = {
    ...siteConfig,
    ...data,
  };
  renderSiteConfig();
  // 关闭首次设置引导
  const guide = document.getElementById('llmSetupGuide');
  if (guide) guide.hidden = true;
  setStatus('站点已保存', 'ok');
}

async function discoverSiteModels() {
  setStatus('获取模型中...', 'working');
  const data = await apiJson('/api/site-models/discover', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({}),
  });
  siteConfig = {
    ...siteConfig,
    ...data,
  };
  renderSiteConfig();
  renderModelConfig();
  setStatus('模型列表已更新', 'ok');
}

async function loadModelConfig() {
  const data = await apiJson('/api/model-config');
  modelConfig = {
    ...modelConfig,
    ...data,
  };
  applyWebConfig(data.web || {});
  if (data.site) {
    siteConfig = {
      ...siteConfig,
      ...data.site,
    };
  }
  renderSiteConfig();
  renderModelConfig();
}

async function saveModelRuntimeConfig() {
  const draft = {
    active_preset: narratorPresetSelect.value,
    narrator: {
      model: narratorModelSelect.value,
    },
    summarizer: {
      model: stateKeeperModelSelect.value,
    },
    state_keeper: {
      model: stateKeeperModelSelect.value,
    },
  };
  const validationError = validateRuntimeDraft(draft);
  if (validationError) {
    if (modelConfigNote) {
      modelConfigNote.textContent = validationError;
      modelConfigNote.dataset.kind = 'error';
    }
    return;
  }
  if (modelConfigNote) {
    modelConfigNote.textContent = '保存模型配置中...';
    modelConfigNote.dataset.kind = '';
  }
  const data = await apiJson('/api/model-config', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(draft),
  });
  modelConfig = {
    ...modelConfig,
    ...data,
  };
  if (data.site) {
    siteConfig = {
      ...siteConfig,
      ...data.site,
    };
  }
  renderSiteConfig();
  renderModelConfig();
  if (modelConfigNote) {
    modelConfigNote.textContent = '模型配置已保存';
    modelConfigNote.dataset.kind = 'ok';
  }
}

async function loadNarratorPresetContent(presetId) {
  if (!presetId) throw new Error('叙事预设不能为空');
  return apiJson(`/api/narrator-preset?preset_id=${encodeURIComponent(presetId)}`);
}

async function openNarratorPresetEditor() {
  const presetId = narratorPresetSelect?.value || modelConfig.active_preset;
  const data = await loadNarratorPresetContent(presetId);
  presetEditorId = data.id || presetId;
  openProfileEditor('preset', `编辑叙事预设：${presetEditorId}.json`, '叙事预设 JSON', data.content || {});
}

async function saveNarratorPresetEditor() {
  if (!presetEditorId) throw new Error('叙事预设不能为空');
  let content;
  try {
    content = JSON.parse(profileEditorInput.value || '{}');
  } catch (err) {
    throw new Error(`JSON 解析失败：${err.message}`);
  }
  await apiJson('/api/narrator-preset', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({action: 'save', preset_id: presetEditorId, content}),
  });
  await loadModelConfig();
}

async function deleteSelectedNarratorPreset() {
  const presetId = narratorPresetSelect?.value || modelConfig.active_preset;
  if (!presetId) throw new Error('叙事预设不能为空');
  const ok = window.confirm(`删除叙事预设 ${presetId}.json？此操作不可撤销。`);
  if (!ok) return;
  const data = await apiJson('/api/narrator-preset', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({action: 'delete', preset_id: presetId}),
  });
  modelConfig = {
    ...modelConfig,
    ...data,
  };
  if (data.site) {
    siteConfig = {
      ...siteConfig,
      ...data.site,
    };
  }
  renderModelConfig();
}

function currentUserDisplayName() {
  const identity = userProfile?.identity || {};
  const name = String(identity.name || identity.courtesyName || userProfile?.name || userProfile?.courtesyName || '').trim();
  return name || 'user';
}

function currentCharacterDisplayName() {
  return String(lastCharacterCard?.name || lastCharacterCard?.title || '').trim() || 'world';
}

function renderUserProfileEditor() {
}

function profileEditorPayloadKey() {
  return profileEditorMode === 'override' ? 'override' : 'profile';
}

function parseProfileEditorJson() {
  try {
    return JSON.parse(profileEditorInput?.value || '{}');
  } catch (err) {
    throw new Error(`结构化 JSON 解析失败：${err.message}`);
  }
}

async function refreshProfilePromptPreview() {
  if (!profileEditorPreviewInput || profileEditorMode === 'preset') return;
  const payloadKey = profileEditorPayloadKey();
  const profile = parseProfileEditorJson();
  const path = profileEditorMode === 'override' ? '/api/character/profile-override/preview' : '/api/user-profile/preview';
  const data = await apiJson(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({[payloadKey]: profile}),
  });
  profileEditorPreviewInput.value = data.prompt_preview || '';
}

async function normalizeProfileSourceText() {
  if (profileEditorMode === 'preset') return;
  const payloadKey = profileEditorPayloadKey();
  const sourceText = profileEditorSourceInput?.value || '';
  const existing = parseProfileEditorJson();
  const path = profileEditorMode === 'override' ? '/api/character/profile-override/normalize' : '/api/user-profile/normalize';
  const data = await apiJson(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({source_text: sourceText, [payloadKey]: existing}),
  });
  const nextProfile = data[payloadKey] || data.profile || {};
  if (profileEditorInput) profileEditorInput.value = JSON.stringify(nextProfile, null, 2);
  if (profileEditorPreviewInput) profileEditorPreviewInput.value = data.prompt_preview || '';
}

function openProfileEditor(mode, title, label, payload, options = {}) {
  profileEditorMode = mode;
  if (profileEditorTitle) profileEditorTitle.textContent = title;
  if (profileEditorLabel) profileEditorLabel.textContent = label;
  if (profileEditorInput) profileEditorInput.value = JSON.stringify(payload || {}, null, 2);
  const isProfileMode = mode === 'base' || mode === 'override';
  if (profileEditorSourceInput) {
    profileEditorSourceInput.value = options.sourceText || '';
    profileEditorSourceInput.closest('.field')?.toggleAttribute('hidden', !isProfileMode);
  }
  if (profileEditorPreviewInput) {
    profileEditorPreviewInput.value = options.promptPreview || '';
    profileEditorPreviewInput.closest('.field')?.toggleAttribute('hidden', !isProfileMode);
  }
  if (profileEditorNormalizeBtn) profileEditorNormalizeBtn.hidden = !isProfileMode;
  if (profileEditorPreviewBtn) profileEditorPreviewBtn.hidden = !isProfileMode;
  if (profileEditorNote) {
    profileEditorNote.textContent = '';
    profileEditorNote.dataset.kind = '';
  }
  if (profileEditorBackdrop) profileEditorBackdrop.hidden = false;
  if (profileEditorPanel) {
    profileEditorPanel.dataset.open = 'true';
    profileEditorPanel.setAttribute('aria-hidden', 'false');
  }
}

function closeProfileEditor() {
  profileEditorMode = '';
  presetEditorId = '';
  if (profileEditorBackdrop) profileEditorBackdrop.hidden = true;
  if (profileEditorPanel) {
    profileEditorPanel.dataset.open = 'false';
    profileEditorPanel.setAttribute('aria-hidden', 'true');
  }
}

function renderCharacterManageGrid() {
  if (!characterManageGrid) return;
  
  const prevBtn = document.getElementById('charCarouselPrev');
  const nextBtn = document.getElementById('charCarouselNext');
  if (prevBtn && nextBtn) {
    if (characterItems.length <= 2) {
      prevBtn.style.display = 'none';
      nextBtn.style.display = 'none';
    } else {
      prevBtn.style.display = 'flex';
      nextBtn.style.display = 'flex';
    }
  }

  characterManageGrid.innerHTML = '';
  
  const sortedItems = [...characterItems].sort((a, b) => {
    if (a.active && !b.active) return -1;
    if (!a.active && b.active) return 1;
    return 0;
  });

  for (const item of sortedItems) {
    const card = document.createElement('section');
    card.className = 'character-manage-card';
    if (item.active) card.dataset.active = 'true';

    const coverWrap = document.createElement('div');
    coverWrap.className = 'character-manage-cover-wrap';
    if (item.cover_url) {
      const img = document.createElement('img');
      img.className = 'character-manage-cover';
      img.src = item.cover_url;
      img.loading = 'lazy';
      img.alt = item.name || item.character_id;
      img.addEventListener('error', () => {
        coverWrap.innerHTML = '';
        const fallback = document.createElement('div');
        fallback.className = 'character-manage-cover-fallback';
        fallback.textContent = (item.name || item.character_id || 'TL').trim().slice(0, 2);
        coverWrap.appendChild(fallback);
      });
      coverWrap.appendChild(img);
    } else {
      const fallback = document.createElement('div');
      fallback.className = 'character-manage-cover-fallback';
      fallback.textContent = (item.name || item.character_id || 'TL').trim().slice(0, 2);
      coverWrap.appendChild(fallback);
    }

    const body = document.createElement('div');
    body.className = 'character-manage-copy';
    const title = document.createElement('strong');
    title.textContent = item.name || item.character_id;
    const scope = document.createElement('p');
    scope.className = 'character-manage-scope';
    scope.textContent = item.character_id;
    const summary = document.createElement('p');
    summary.className = 'character-manage-summary';
    const rawSummary = String(item.summary || item.subtitle || '暂无简介').replace(/\s+/g, ' ').trim();
    summary.textContent = rawSummary.length > 64 ? `${rawSummary.slice(0, 64)}...` : rawSummary;
    body.appendChild(title);
    if (String(item.character_id || '').trim() !== String(item.name || '').trim()) {
      body.appendChild(scope);
    }
    body.appendChild(summary);

    const actions = document.createElement('div');
    actions.className = 'character-manage-actions';
    const rebuildBtn = document.createElement('button');
    rebuildBtn.type = 'button';
    rebuildBtn.className = 'subtle-btn';
    rebuildBtn.textContent = '重生成世界书';
    rebuildBtn.addEventListener('click', async () => {
      if (!window.confirm(`重新生成角色卡“${item.name || item.character_id}”的瘦身世界书吗？`)) return;
      rebuildBtn.disabled = true;
      const previousText = rebuildBtn.textContent;
      rebuildBtn.textContent = '生成中...';
      try {
        if (characterManageNote) {
          characterManageNote.textContent = `正在重新生成世界书：${item.name || item.character_id}`;
          characterManageNote.dataset.kind = '';
        }
        const data = await apiJson('/api/character/rebuild-lorebook', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({character_id: item.character_id}),
        });
        characterItems = data.characters || characterItems;
        renderCharacterSelect();
        const report = data.lorebook_distillation || {};
        if (characterManageNote) {
          characterManageNote.textContent = `世界书已重生成：foundation ${report.foundation_rules ?? 0} 条，index ${report.index_items ?? 0} 条（${report.provider || 'unknown'}）`;
          characterManageNote.dataset.kind = 'ok';
        }
      } catch (err) {
        if (characterManageNote) {
          characterManageNote.textContent = `世界书重生成失败：${err.message}`;
          characterManageNote.dataset.kind = 'error';
        }
      } finally {
        rebuildBtn.disabled = false;
        rebuildBtn.textContent = previousText;
      }
    });
    actions.appendChild(rebuildBtn);
    if (item.active) {
      const activeTag = document.createElement('span');
      activeTag.className = 'character-manage-active';
      activeTag.textContent = '当前激活';
      actions.appendChild(activeTag);
    } else {
      const deleteBtn = document.createElement('button');
      deleteBtn.type = 'button';
      deleteBtn.className = 'subtle-danger';
      deleteBtn.textContent = '删除';
      deleteBtn.addEventListener('click', async () => {
        if (!window.confirm(`确定要删除角色卡“${item.name || item.character_id}”吗？此操作会删除该角色卡目录及其会话。`)) return;
        try {
          const data = await apiJson('/api/character/delete', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({character_id: item.character_id}),
          });
          characterItems = data.characters || [];
          renderCharacterCard(data.character_card || null);
          renderCharacterSelect();
          renderCharacterManageGrid();
          if (characterManageNote) {
            characterManageNote.textContent = `已删除角色卡：${data.deleted_character_id}`;
            characterManageNote.dataset.kind = 'ok';
          }
        } catch (err) {
          if (characterManageNote) {
            characterManageNote.textContent = err.message;
            characterManageNote.dataset.kind = 'error';
          }
        }
      });
      actions.appendChild(deleteBtn);

      card.addEventListener('click', async (event) => {
        if (event.target instanceof HTMLElement && event.target.closest('button')) return;
        if (!window.confirm(`切换到角色卡“${item.name || item.character_id}”吗？`)) return;
        try {
          if (characterManageNote) {
            characterManageNote.textContent = `正在切换到：${item.name || item.character_id}`;
            characterManageNote.dataset.kind = '';
          }
          setStatus('切换角色卡中...', 'working');
          await selectCharacter(item.character_id);
          closeSettings();
          if (characterManageNote) {
            characterManageNote.textContent = `已切换到：${item.name || item.character_id}`;
            characterManageNote.dataset.kind = 'ok';
          }
          setStatus('角色卡已切换', 'ok');
        } catch (err) {
          setStatus(`切换失败：${err.message}`, 'error');
          if (characterManageNote) {
            characterManageNote.textContent = `切换失败：${err.message}`;
            characterManageNote.dataset.kind = 'error';
          }
        }
      });
    }

    card.appendChild(coverWrap);
    card.appendChild(body);
    card.appendChild(actions);
    characterManageGrid.appendChild(card);
  }
}

async function loadUserProfile() {
  const data = await apiJson('/api/user-profile');
  userProfile = data.profile || {};
  userProfileSourceText = data.source_text || '';
  userProfilePromptPreview = data.prompt_preview || '';
  userAvatarUrl = data.avatar_url || null;
  renderUserProfileEditor();
  renderTopbarContext();
}

async function loadCharacterProfileOverride() {
  const data = await apiJson('/api/character/profile-override');
  currentCharacterProfileOverride = data.override || {};
  currentCharacterProfileOverrideSourceText = data.source_text || '';
  currentCharacterProfileOverridePromptPreview = data.prompt_preview || '';
}

async function saveUserProfile() {
  const profile = parseProfileEditorJson();
  const data = await apiJson('/api/user-profile', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({profile, source_text: profileEditorSourceInput?.value || ''}),
  });
  userProfile = data.profile || {};
  userProfileSourceText = data.source_text || '';
  userProfilePromptPreview = data.prompt_preview || '';
  userAvatarUrl = data.avatar_url || userAvatarUrl;
}

async function uploadUserAvatar() {
  const file = userAvatarFileInput?.files?.[0];
  if (!file) throw new Error('请选择头像文件');
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  const data = await apiJson('/api/user-avatar', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      filename: file.name,
      file_base64: btoa(binary),
    }),
  });
  userAvatarUrl = data.avatar_url ? `${data.avatar_url}?t=${Date.now()}` : null;
}

async function deleteUserAvatar() {
  const data = await apiJson('/api/user-avatar/delete', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({}),
  });
  userAvatarUrl = data.avatar_url || null;
}

function renderMessages(items) {
  lastHistoryItems = items;
  messagesEl.innerHTML = '';

  const allItems = [...items];
  if (pendingUserMessage) {
    allItems.push({role: 'user', content: pendingUserMessage, pending: true});
  }
  if (!allItems.length) {
    const empty = document.createElement('section');
    empty.className = 'empty-session-card';
    const title = document.createElement('h2');
    title.textContent = `${currentUserDisplayName()} · ${currentCharacterDisplayName()}`;
    const note = document.createElement('p');
    note.textContent = '当前角色卡下还没有可继续的会话。你可以直接开始新对话，或先导入已有聊天记录。';
    const actions = document.createElement('div');
    actions.className = 'empty-session-actions';
    const newBtn = document.createElement('button');
    newBtn.type = 'button';
    newBtn.textContent = '开始新对话';
    newBtn.addEventListener('click', async () => {
      newBtn.disabled = true;
      setStatus('新游戏初始化中...', 'working');
      try {
        await startNewGame();
        setStatus('已开始新对话', 'ok');
      } catch (err) {
        setStatus(`错误：${err.message}`, 'error');
      } finally {
        newBtn.disabled = false;
      }
    });
    const importBtn = document.createElement('button');
    importBtn.type = 'button';
    importBtn.className = 'subtle-btn';
    importBtn.textContent = '导入聊天记录';
    importBtn.addEventListener('click', () => openSettings('import'));
    actions.appendChild(newBtn);
    actions.appendChild(importBtn);
    empty.appendChild(title);
    empty.appendChild(note);
    empty.appendChild(actions);
    messagesEl.appendChild(empty);
    return;
  }
  const lastAssistantIndex = allItems.map(i => i.role).lastIndexOf('assistant');
  const latestCommittedUserIndex = !pendingUserMessage
    ? allItems.map(i => i.role).lastIndexOf('user')
    : -1;
  let i = 0;
  for (const item of allItems) {
    const article = document.createElement('article');
    article.className = `msg ${item.role}`;
    if (item.pending) article.classList.add('pending');
    const head = document.createElement('div');
    head.className = 'msg-head';
    const avatar = document.createElement(item.role === 'assistant' && lastCharacterCard?.cover_url ? 'img' : 'div');
    avatar.className = `msg-avatar ${item.role}`;
    if (avatar instanceof HTMLImageElement) {
      avatar.src = lastCharacterCard.cover_url;
      avatar.alt = currentCharacterDisplayName();
    } else {
      const text = item.role === 'user' ? currentUserDisplayName() : currentCharacterDisplayName();
      avatar.textContent = (text || '?').trim().slice(0, 1).toUpperCase();
      if (item.role === 'user' && userAvatarUrl) {
        avatar.style.backgroundImage = `url("${userAvatarUrl}")`;
        avatar.textContent = '';
        avatar.classList.add('has-image');
      }
    }
    const label = document.createElement('div');
    label.className = 'msg-label';
    label.textContent = item.role === 'user' ? currentUserDisplayName() : currentCharacterDisplayName();
    head.appendChild(avatar);
    head.appendChild(label);
    const body = document.createElement('div');
    body.className = 'msg-body';
    if (item.role === 'assistant') {
      body.innerHTML = renderMarkdown(item.content);
      const worldChip = buildWorldCheckChip(item.world_check);
      if (worldChip) body.appendChild(worldChip);
      if (i === lastAssistantIndex && !pendingUserMessage) {
        const wrap = document.createElement('div');
        wrap.className = 'msg-regenerate-wrap';
        const btn = document.createElement('button');
        btn.className = 'msg-regenerate-btn';
        btn.type = 'button';
        btn.title = '重新生成上一条';
        btn.setAttribute('aria-label', '重新生成上一条');
        btn.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 2v6h-6"></path><path d="M3 12a9 9 0 1 0 2.63-6.37L21 8"></path></svg>';
        btn.addEventListener('click', async () => {
          btn.disabled = true;
          btn.classList.add('loading');
          setStatus('重新生成中...', 'working');
          try {
            await regenerateLast();
            setStatus('已重新生成', 'ok');
          } catch (err) {
            setStatus(`错误：${err.message}`, 'error');
            btn.disabled = false;
            btn.classList.remove('loading');
          }
        });
        wrap.appendChild(btn);
        body.appendChild(wrap);
      }
    } else {
      body.textContent = item.content;
      if (i === latestCommittedUserIndex && !item.pending) {
        const wrap = document.createElement('div');
        wrap.className = 'msg-regenerate-wrap msg-delete-wrap';
        const btn = document.createElement('button');
        btn.className = 'msg-regenerate-btn msg-delete-turn-btn';
        btn.type = 'button';
        btn.title = '删除最后一轮';
        btn.setAttribute('aria-label', '删除最后一轮');
        btn.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"></path><path d="M8 6V4h8v2"></path><path d="M19 6l-1 14H6L5 6"></path><path d="M10 11v5"></path><path d="M14 11v5"></path></svg>';
        btn.addEventListener('click', async () => {
          if (!window.confirm('删除最后一轮输入和回复？这会一起回滚本轮状态记录。')) return;
          btn.disabled = true;
          btn.classList.add('loading');
          setStatus('删除最后一轮中...', 'working');
          try {
            await deleteLatestTurn();
            setStatus('已删除最后一轮', 'ok');
          } catch (err) {
            setStatus(`错误：${err.message}`, 'error');
            btn.disabled = false;
            btn.classList.remove('loading');
          }
        });
        wrap.appendChild(btn);
        body.appendChild(wrap);
      }
    }
    article.appendChild(head);
    article.appendChild(body);
    messagesEl.appendChild(article);
    i++;
  }

  if (historyToolbar) historyToolbar.hidden = true;
  if (loadEarlierBtn) {
    loadEarlierBtn.disabled = isLoadingEarlierHistory;
    loadEarlierBtn.textContent = isLoadingEarlierHistory ? '加载中...' : '加载更早记录';
  }

  if (shouldStickToBottom) {
    scrollToLatest({ smooth: false });
  }
}

function renderMarkdown(text) {
  if (typeof marked !== 'undefined') {
    const root = document.createElement('div');
    const escaped = String(text || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    root.innerHTML = marked.parse(escaped, { breaks: true, gfm: true });
    root.querySelectorAll('script, iframe, object, embed, link, meta, style, form').forEach((node) => {
      node.remove();
    });
    root.querySelectorAll('*').forEach(node => {
      for (const attr of [...node.attributes]) {
        const name = attr.name.toLowerCase();
        const value = attr.value.trim().toLowerCase();
        if (name.startsWith('on') || name === 'style') {
          node.removeAttribute(attr.name);
        } else if ((name === 'href' || name === 'src') && value && !value.startsWith('#') && !value.startsWith('/') && !value.startsWith('http://') && !value.startsWith('https://')) {
          node.removeAttribute(attr.name);
        }
      }
    });
    return root.innerHTML;
  }
  return text.replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function scrollToLatest(options = {}) {
  const smooth = Boolean(options.smooth);
  let passes = 3;
  const run = () => {
    messagesEl.scrollTo({
      top: messagesEl.scrollHeight,
      behavior: smooth && passes === 3 ? 'smooth' : 'auto'
    });
    passes -= 1;
    if (passes > 0) {
      requestAnimationFrame(run);
    }
  };
  requestAnimationFrame(run);
}

function focusLatestAssistant(options = {}) {
  scrollToLatest(options);
}

function jumpToConversationEnd() {
  shouldStickToBottom = true;
  historyRevealAllowed = false;
  focusLatestAssistant({ smooth: false });
  requestAnimationFrame(updateHistoryToolbarVisibility);
}

function isNearBottom(threshold = 96) {
  const distance = messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight;
  return distance <= threshold;
}

let currentMemoryData = null;

function stopMemoryPolling() {
  if (memoryPollInterval) {
    clearInterval(memoryPollInterval);
    memoryPollInterval = null;
  }
}

function startMemoryPolling() {
  if (memoryPollInterval) return;
  memoryPollInterval = setInterval(async () => {
    if (!sessionId() || debugFloatPanel?.dataset.open !== 'true') {
      stopMemoryPolling();
      return;
    }
    await loadMemory();
  }, 2000);
}

async function loadMemory() {
  const sid = sessionId();
  if (!sid) return;
  try {
    const data = await apiJson(`/api/memory?session_id=${encodeURIComponent(sid)}`);
    currentMemoryData = data;
    renderMemoryPanel(data);
    loadInjectionTrace(sid, data.records_notices || []);
    if (data.job_status?.running || data.turn_summaries?.some(t => t.status === 'pending')) {
      startMemoryPolling();
    } else {
      stopMemoryPolling();
    }
  } catch (err) {
    console.error('loadMemory failed:', err);
  }
}

function renderMemoryPanel(data) {
  if (!data) return;
  renderMemoryState(data.state || {});
  renderTurnSummaries(data.turn_summaries || [], data.progress?.big_summary || '');
  renderBigSummaries(data.big_summaries || [], data.progress?.super_summary || '');
  renderSuperSummaries(data.super_summaries || []);
}

async function loadInjectionTrace(sid, notices = []) {
  const noticesEl = document.getElementById('recordsNoticesView');
  const viewEl = document.getElementById('injectionView');
  const badgeEl = document.getElementById('injectionTurnBadge');
  if (!viewEl) return;

  if (noticesEl) {
    noticesEl.innerHTML = '';
    for (const n of (notices || []).slice(-5)) {
      const div = document.createElement('div');
      div.className = 'summary-item';
      div.textContent = `[提示] ${n.message || n.content || ''}`;
      noticesEl.appendChild(div);
    }
  }

  try {
    const res = await apiJson(`/api/memory/injection?session_id=${encodeURIComponent(sid)}`);
    if (badgeEl) {
      badgeEl.textContent = res.turn_id ? `${res.turn_id}` : '';
    }
    renderInjectionTrace(viewEl, res);
  } catch (err) {
    console.error('loadInjectionTrace failed:', err);
  }
}

function renderInjectionTrace(container, res) {
  container.innerHTML = '';
  const injected = res?.injected || [];
  const nearMisses = res?.near_misses || [];
  if (!injected.length && !nearMisses.length) {
    const empty = document.createElement('div');
    empty.className = 'summary-item';
    empty.textContent = '暂无本轮注入记录（请确认已启用 memory.records_enabled）。';
    container.appendChild(empty);
    return;
  }

  const byBlock = {};
  for (const item of injected) {
    const blk = item.block || '【召回记忆】';
    if (!byBlock[blk]) byBlock[blk] = [];
    byBlock[blk].push(item);
  }

  const makeRow = (item, isDropped = false) => {
    const row = document.createElement('div');
    row.className = 'summary-item';
    const reasons = (item.reasons || []).join(' · ') || (isDropped ? item.drop_reason || '' : '命中');
    const dropTag = isDropped && item.drop_reason ? ` [未注入:${item.drop_reason}]` : '';
    const conflictTag = item.conflict_with ? ` [冲突提示: 与“${item.conflict_with}”冲突 (${item.conflict_reason || ''})]` : '';
    const line = document.createElement('div');
    line.textContent = `[${item.owner || '世界'}] ${item.content || ''} （分数 ${item.score ?? 0} | ${reasons}${dropTag}${conflictTag}）`;
    row.appendChild(line);

    if (item.kind === 'record' && item.id) {
      const actions = document.createElement('div');
      actions.className = 'panel-section-actions';
      const pinBtn = document.createElement('button');
      pinBtn.type = 'button';
      pinBtn.className = 'subtle-btn';
      pinBtn.textContent = item.pinned ? '取消置顶' : '置顶';
      pinBtn.addEventListener('click', async () => {
        await apiJson('/api/memory/record/pin', {
          method: 'POST',
          body: JSON.stringify({ session_id: sessionId(), record_id: item.id, pinned: !item.pinned }),
        });
        await loadMemory();
      });

      const flagBtn = document.createElement('button');
      flagBtn.type = 'button';
      flagBtn.className = 'subtle-btn';
      flagBtn.textContent = item.flagged_wrong ? '撤销标错' : '标错';
      flagBtn.addEventListener('click', async () => {
        let correction = '';
        if (!item.flagged_wrong) {
          correction = window.prompt('可选：输入一句更正（留空则仅标错排除）', '') || '';
        }
        await apiJson('/api/memory/record/flag', {
          method: 'POST',
          body: JSON.stringify({ session_id: sessionId(), record_id: item.id, flagged_wrong: !item.flagged_wrong, correction }),
        });
        await loadMemory();
      });
      actions.appendChild(pinBtn);
      actions.appendChild(flagBtn);
      row.appendChild(actions);
    }
    return row;
  };

  for (const [blk, items] of Object.entries(byBlock)) {
    const h = document.createElement('div');
    h.className = 'summary-meta';
    h.textContent = `${blk}（已注入 ${items.length} 条）`;
    container.appendChild(h);
    for (const item of items) container.appendChild(makeRow(item, false));
  }

  if (nearMisses.length) {
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.className = 'summary-meta';
    summary.textContent = `差一点进来的前 ${nearMisses.length} 条`;
    details.appendChild(summary);
    for (const item of nearMisses) details.appendChild(makeRow(item, true));
    container.appendChild(details);
  }
}

function renderMemoryState(state) {
  if (!stateViewEl) return;
  stateViewEl.innerHTML = '';
  const table = document.createElement('table');
  table.className = 'state-table';
  const rows = [
    ['时间', state.time || '待确认'],
    ['地点', state.location || '待确认'],
    ['在场人物', (state.onstage || []).join('、') || '无'],
    ['当前目标', state.goal || '待确认'],
    ['当前风险', (state.risks || []).join('；') || '暂无'],
  ];
  for (const [k, v] of rows) {
    const tr = document.createElement('tr');
    const th = document.createElement('th');
    th.textContent = k;
    const td = document.createElement('td');
    td.textContent = v;
    tr.appendChild(th);
    tr.appendChild(td);
    table.appendChild(tr);
  }
  if (state.items?.length) {
    const tr = document.createElement('tr');
    const th = document.createElement('th');
    th.textContent = '重要物品';
    const td = document.createElement('td');
    td.textContent = state.items.map(it => `${it.name || ''}（持有：${it.holder || '未知'}）`).join('；');
    tr.appendChild(th);
    tr.appendChild(td);
    table.appendChild(tr);
  }
  if (state.secrets?.length) {
    const tr = document.createElement('tr');
    const th = document.createElement('th');
    th.textContent = '秘密与知情';
    const td = document.createElement('td');
    td.textContent = state.secrets.map(s => `${s.content} (知情：${(s.knowers || []).join('、')})`).join('；');
    tr.appendChild(th);
    tr.appendChild(td);
    table.appendChild(tr);
  }
  stateViewEl.appendChild(table);
}

function renderTurnSummaries(turns, progressStr) {
  if (turnSummaryProgressBadge) {
    turnSummaryProgressBadge.textContent = progressStr || '';
  }
  if (!turnSummariesList) return;
  turnSummariesList.innerHTML = '';
  const reversedTurns = [...turns].reverse();
  for (const t of reversedTurns) {
    const itemEl = document.createElement('div');
    itemEl.className = 'summary-item';

    const headerEl = document.createElement('div');
    headerEl.className = 'summary-item-header';
    const titleEl = document.createElement('strong');
    titleEl.textContent = `第${t.turn}轮`;
    headerEl.appendChild(titleEl);

    const statusBadge = document.createElement('span');
    statusBadge.className = 'status-tag';
    if (t.status === 'pending') {
      statusBadge.textContent = '生成中';
      statusBadge.dataset.status = 'pending';
    } else if (t.status === 'failed') {
      statusBadge.textContent = '失败';
      statusBadge.dataset.status = 'failed';
    } else if (t.edited) {
      statusBadge.textContent = '已编辑';
      statusBadge.dataset.status = 'edited';
    }
    if (statusBadge.textContent) headerEl.appendChild(statusBadge);

    const actionsEl = document.createElement('div');
    actionsEl.className = 'summary-item-actions';

    const editBtn = document.createElement('button');
    editBtn.className = 'subtle-btn';
    editBtn.type = 'button';
    editBtn.textContent = '编辑';
    editBtn.setAttribute('aria-label', `编辑第${t.turn}轮小结`);

    const regenBtn = document.createElement('button');
    regenBtn.className = 'subtle-btn';
    regenBtn.type = 'button';
    regenBtn.textContent = '重写';
    regenBtn.setAttribute('aria-label', `重写第${t.turn}轮小结`);

    actionsEl.appendChild(editBtn);
    actionsEl.appendChild(regenBtn);
    headerEl.appendChild(actionsEl);
    itemEl.appendChild(headerEl);

    const contentEl = document.createElement('div');
    contentEl.className = 'summary-item-content';
    contentEl.innerHTML = renderMarkdown(t.summary || (t.status === 'pending' ? '正在提炼小结...' : '暂无内容'));
    itemEl.appendChild(contentEl);

    editBtn.onclick = () => {
      if (itemEl.querySelector('textarea')) return;
      contentEl.hidden = true;
      const editorWrap = document.createElement('div');
      editorWrap.className = 'item-editor-wrap';
      const ta = document.createElement('textarea');
      ta.value = t.summary || '';
      ta.rows = 4;
      const saveBtn = document.createElement('button');
      saveBtn.className = 'primary-btn';
      saveBtn.type = 'button';
      saveBtn.textContent = '保存';
      const cancelBtn = document.createElement('button');
      cancelBtn.className = 'subtle-btn';
      cancelBtn.type = 'button';
      cancelBtn.textContent = '取消';

      saveBtn.onclick = async () => {
        await apiJson('/api/memory/turn-summary', {
          method: 'POST',
          body: JSON.stringify({ session_id: sessionId(), turn: t.turn, summary: ta.value })
        });
        await loadMemory();
      };
      cancelBtn.onclick = () => {
        editorWrap.remove();
        contentEl.hidden = false;
      };
      editorWrap.appendChild(ta);
      editorWrap.appendChild(saveBtn);
      editorWrap.appendChild(cancelBtn);
      itemEl.appendChild(editorWrap);
    };

    regenBtn.onclick = async () => {
      let force = false;
      if (t.edited) {
        if (!confirm('重新生成会覆盖你的手动修改，确认继续？')) return;
        force = true;
      }
      try {
        await apiJson('/api/memory/turn-summary/regenerate', {
          method: 'POST',
          body: JSON.stringify({ session_id: sessionId(), turn: t.turn, force })
        });
        await loadMemory();
      } catch (err) {
        if (err.status === 409) {
          if (confirm('该小结已手动编辑，确认强行覆盖重写？')) {
            await apiJson('/api/memory/turn-summary/regenerate', {
              method: 'POST',
              body: JSON.stringify({ session_id: sessionId(), turn: t.turn, force: true })
            });
            await loadMemory();
          }
        }
      }
    };

    turnSummariesList.appendChild(itemEl);
  }
}

function renderBigSummaries(bigs, progressStr) {
  if (bigSummaryProgressBadge) {
    bigSummaryProgressBadge.textContent = progressStr || '';
  }
  if (!bigSummariesList) return;
  bigSummariesList.innerHTML = '';
  for (const b of bigs) {
    const itemEl = document.createElement('div');
    itemEl.className = 'summary-item';

    const headerEl = document.createElement('div');
    headerEl.className = 'summary-item-header';
    const titleEl = document.createElement('strong');
    titleEl.textContent = `B${b.index} · 第${b.turn_start}-${b.turn_end}轮`;
    headerEl.appendChild(titleEl);

    if (b.status === 'pending') {
      const tag = document.createElement('span'); tag.className = 'status-tag'; tag.dataset.status = 'pending'; tag.textContent = '生成中'; headerEl.appendChild(tag);
    } else if (b.status === 'failed') {
      const tag = document.createElement('span'); tag.className = 'status-tag'; tag.dataset.status = 'failed'; tag.textContent = '失败'; headerEl.appendChild(tag);
    } else if (b.stale) {
      const tag = document.createElement('span'); tag.className = 'status-tag'; tag.dataset.status = 'stale'; tag.textContent = '可能过期'; headerEl.appendChild(tag);
    } else if (b.edited) {
      const tag = document.createElement('span'); tag.className = 'status-tag'; tag.dataset.status = 'edited'; tag.textContent = '已编辑'; headerEl.appendChild(tag);
    }
    if (b.restored_stars?.length) {
      const tag = document.createElement('span'); tag.className = 'status-tag'; tag.textContent = `已自动补回★: ${b.restored_stars.join('、')}`; headerEl.appendChild(tag);
    }

    const actionsEl = document.createElement('div');
    actionsEl.className = 'summary-item-actions';
    const editBtn = document.createElement('button'); editBtn.className = 'subtle-btn'; editBtn.type = 'button'; editBtn.textContent = '编辑'; editBtn.setAttribute('aria-label', `编辑大总结B${b.index}`);
    const regenBtn = document.createElement('button'); regenBtn.className = 'subtle-btn'; regenBtn.type = 'button'; regenBtn.textContent = '重新生成'; regenBtn.setAttribute('aria-label', `重新生成大总结B${b.index}`);
    actionsEl.appendChild(editBtn); actionsEl.appendChild(regenBtn);
    headerEl.appendChild(actionsEl);
    itemEl.appendChild(headerEl);

    const contentEl = document.createElement('div');
    contentEl.className = 'summary-item-content';
    contentEl.innerHTML = renderMarkdown(b.content || '');
    itemEl.appendChild(contentEl);

    editBtn.onclick = () => {
      if (itemEl.querySelector('textarea')) return;
      contentEl.hidden = true;
      const editorWrap = document.createElement('div');
      editorWrap.className = 'item-editor-wrap';
      const ta = document.createElement('textarea'); ta.value = b.content || ''; ta.rows = 10;
      const saveBtn = document.createElement('button'); saveBtn.className = 'primary-btn'; saveBtn.type = 'button'; saveBtn.textContent = '保存';
      const cancelBtn = document.createElement('button'); cancelBtn.className = 'subtle-btn'; cancelBtn.type = 'button'; cancelBtn.textContent = '取消';
      saveBtn.onclick = async () => {
        await apiJson('/api/memory/big-summary', {
          method: 'POST',
          body: JSON.stringify({ session_id: sessionId(), index: b.index, content: ta.value })
        });
        await loadMemory();
      };
      cancelBtn.onclick = () => { editorWrap.remove(); contentEl.hidden = false; };
      editorWrap.appendChild(ta); editorWrap.appendChild(saveBtn); editorWrap.appendChild(cancelBtn);
      itemEl.appendChild(editorWrap);
    };

    regenBtn.onclick = async () => {
      let force = false;
      if (b.edited) {
        if (!confirm('重新生成大总结会覆盖你的手动修改，确认继续？')) return;
        force = true;
      }
      try {
        await apiJson('/api/memory/big-summary/regenerate', {
          method: 'POST',
          body: JSON.stringify({ session_id: sessionId(), index: b.index, force })
        });
        await loadMemory();
      } catch (err) {
        if (err.status === 409 && confirm('大总结已手动编辑，确认强行覆盖重新生成？')) {
          await apiJson('/api/memory/big-summary/regenerate', {
            method: 'POST',
            body: JSON.stringify({ session_id: sessionId(), index: b.index, force: true })
          });
          await loadMemory();
        }
      }
    };
    bigSummariesList.appendChild(itemEl);
  }
}

function renderSuperSummaries(supers) {
  if (!superSummariesList) return;
  superSummariesList.innerHTML = '';
  for (const s of supers) {
    const itemEl = document.createElement('div');
    itemEl.className = 'summary-item';

    const headerEl = document.createElement('div');
    headerEl.className = 'summary-item-header';
    const titleEl = document.createElement('strong');
    titleEl.textContent = `S${s.index} · 第${s.turn_start}-${s.turn_end}轮`;
    headerEl.appendChild(titleEl);

    if (s.status === 'pending') {
      const tag = document.createElement('span'); tag.className = 'status-tag'; tag.dataset.status = 'pending'; tag.textContent = '生成中'; headerEl.appendChild(tag);
    } else if (s.status === 'failed') {
      const tag = document.createElement('span'); tag.className = 'status-tag'; tag.dataset.status = 'failed'; tag.textContent = '失败'; headerEl.appendChild(tag);
    } else if (s.edited) {
      const tag = document.createElement('span'); tag.className = 'status-tag'; tag.dataset.status = 'edited'; tag.textContent = '已编辑'; headerEl.appendChild(tag);
    }

    const actionsEl = document.createElement('div');
    actionsEl.className = 'summary-item-actions';
    const editBtn = document.createElement('button'); editBtn.className = 'subtle-btn'; editBtn.type = 'button'; editBtn.textContent = '编辑'; editBtn.setAttribute('aria-label', `编辑超级总结S${s.index}`);
    const regenBtn = document.createElement('button'); regenBtn.className = 'subtle-btn'; regenBtn.type = 'button'; regenBtn.textContent = '重新生成'; regenBtn.setAttribute('aria-label', `重新生成超级总结S${s.index}`);
    actionsEl.appendChild(editBtn); actionsEl.appendChild(regenBtn);
    headerEl.appendChild(actionsEl);
    itemEl.appendChild(headerEl);

    const contentEl = document.createElement('div');
    contentEl.className = 'summary-item-content';
    contentEl.innerHTML = renderMarkdown(s.content || '');
    itemEl.appendChild(contentEl);

    editBtn.onclick = () => {
      if (itemEl.querySelector('textarea')) return;
      contentEl.hidden = true;
      const editorWrap = document.createElement('div');
      editorWrap.className = 'item-editor-wrap';
      const ta = document.createElement('textarea'); ta.value = s.content || ''; ta.rows = 12;
      const saveBtn = document.createElement('button'); saveBtn.className = 'primary-btn'; saveBtn.type = 'button'; saveBtn.textContent = '保存';
      const cancelBtn = document.createElement('button'); cancelBtn.className = 'subtle-btn'; cancelBtn.type = 'button'; cancelBtn.textContent = '取消';
      saveBtn.onclick = async () => {
        await apiJson('/api/memory/super-summary', {
          method: 'POST',
          body: JSON.stringify({ session_id: sessionId(), index: s.index, content: ta.value })
        });
        await loadMemory();
      };
      cancelBtn.onclick = () => { editorWrap.remove(); contentEl.hidden = false; };
      editorWrap.appendChild(ta); editorWrap.appendChild(saveBtn); editorWrap.appendChild(cancelBtn);
      itemEl.appendChild(editorWrap);
    };

    regenBtn.onclick = async () => {
      let force = false;
      if (s.edited) {
        if (!confirm('重新生成超级总结会覆盖你的手动修改，确认继续？')) return;
        force = true;
      }
      try {
        await apiJson('/api/memory/super-summary/regenerate', {
          method: 'POST',
          body: JSON.stringify({ session_id: sessionId(), index: s.index, force })
        });
        await loadMemory();
      } catch (err) {
        if (err.status === 409 && confirm('超级总结已手动编辑，确认强行覆盖重新生成？')) {
          await apiJson('/api/memory/super-summary/regenerate', {
            method: 'POST',
            body: JSON.stringify({ session_id: sessionId(), index: s.index, force: true })
          });
          await loadMemory();
        }
      }
    };
    superSummariesList.appendChild(itemEl);
  }
}

function renderState(state) {
  renderMemoryState(state);
}

function renderDebug(debug) {
  if (regenerateBtn) {
    const isPartial = debug && debug.completion_status === 'partial';
    regenerateBtn.hidden = !isPartial;
  }
}

function renderSessionAudit(audit) {}
async function runSessionAudit() { return {}; }
async function loadEntity(entityId) { return {}; }

async function regenerateLast() {
  const data = await apiJson('/api/regenerate-last', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({session_id: sessionId(), allow_complete: true})
  });
  pendingUserMessage = null;
  await loadHistory();
  renderState(data.state_snapshot || {});
  await loadMemory();
  renderDebug(data.debug || null);
  shouldStickToBottom = true;
  focusLatestAssistant({ smooth: false });
}

async function deleteLatestTurn() {
  const data = await apiJson('/api/delete-latest-turn', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({session_id: sessionId()})
  });
  pendingUserMessage = null;
  pendingClientTurnId = null;
  applyWebConfig(data.web || {});
  renderMessages(data.messages || []);
  renderState(data.state_snapshot || {});
  await loadMemory();
  renderCharacterCard(data.character_card || lastCharacterCard);
  renderDebug({delete_latest_turn: {turn_id: data.deleted_turn_id || null}});
  updateSessionIndicator();
  shouldStickToBottom = true;
  focusLatestAssistant({ smooth: false });
}

async function loadHistory() {
  if (!sessionId()) {
    pendingUserMessage = null;
    historyHasMore = false;
    historyNextBefore = null;
    historyRevealAllowed = false;
    renderMessages([]);
    updateHistoryToolbarVisibility();
    updateSessionIndicator();
    return;
  }
  const data = await apiJson(`/api/history?session_id=${encodeURIComponent(sessionId())}`);
  applyWebConfig(data.web || {});
  const wasNearBottom = isNearBottom();
  pendingUserMessage = null;
  historyHasMore = Boolean(data.has_more);
  historyNextBefore = data.next_before;
  renderCharacterCard(data.character_card || lastCharacterCard);
  updateSessionIndicator();
  renderMessages(data.messages || []);
  updateHistoryToolbarVisibility();
  if (wasNearBottom) {
    shouldStickToBottom = true;
  }
}

async function loadEarlierHistory() {
  if (!sessionId() || !historyHasMore || historyNextBefore == null || isLoadingEarlierHistory) {
    return;
  }
  isLoadingEarlierHistory = true;
  shouldStickToBottom = false;
  renderMessages(lastHistoryItems);
  const previousHeight = messagesEl.scrollHeight;
  try {
    const data = await apiJson(`/api/history?session_id=${encodeURIComponent(sessionId())}&before=${encodeURIComponent(historyNextBefore)}`);
    applyWebConfig(data.web || {});
    historyHasMore = Boolean(data.has_more);
    historyNextBefore = data.next_before;
    lastHistoryItems = [...(data.messages || []), ...lastHistoryItems];
    renderMessages(lastHistoryItems);
    requestAnimationFrame(() => {
      const nextHeight = messagesEl.scrollHeight;
      messagesEl.scrollTop = Math.max(0, nextHeight - previousHeight);
    });
  } finally {
    isLoadingEarlierHistory = false;
    updateHistoryToolbarVisibility();
    if (loadEarlierBtn) {
      loadEarlierBtn.disabled = false;
      loadEarlierBtn.textContent = '加载更早记录';
    }
  }
}

async function loadState() {
  if (!sessionId()) {
    renderState({});
    updateSessionIndicator();
    return;
  }
  const data = await apiJson(`/api/state?session_id=${encodeURIComponent(sessionId())}`);
  applyWebConfig(data.web || {});
  renderCharacterCard(data.character_card || lastCharacterCard);
  updateSessionIndicator();
  renderState(data.state || {});
}

async function selectCharacter(characterId) {
  await apiJson('/api/character/select', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({character_id: characterId}),
  });
  await loadCharacters();
  currentSessionId = '';
  renderCharacterSelect();
  await Promise.all([loadSessions(), loadCharacterProfileOverride()]);
  resetSidePanels();
  if (currentSessionId) {
    await loadHistory();
    await loadState();
    jumpToConversationEnd();
  } else {
    renderMessages([]);
    renderState({});
  }
  renderTopbarContext();
}

async function importCharacterCard() {
  const file = characterImportFileInput?.files?.[0];
  if (!file) {
    throw new Error('请选择要导入的角色卡文件');
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  const data = await apiJson('/api/characters/import', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      filename: file.name,
      file_base64: btoa(binary),
      target_name: characterImportNameInput?.value?.trim() || '',
    }),
  });
  characterItems = data.characters || [];
  currentSessionId = '';
  renderCharacterCard(data.character_card || lastCharacterCard);
  renderCharacterSelect();
  await loadCharacterProfileOverride();
  hideCharacterProfileDraft();
  if (data.player_profile_override_draft && typeof data.player_profile_override_draft === 'object') {
    showCharacterProfileDraft(data.player_profile_override_draft);
  }
  if (characterImportFileInput) characterImportFileInput.value = '';
  if (characterImportNameInput) characterImportNameInput.value = '';
  await loadSessions();
  resetSidePanels();
  if (currentSessionId) {
    await loadHistory();
    await loadState();
    jumpToConversationEnd();
  } else {
    renderMessages([]);
    renderState({});
  }
}

async function startNewGame() {
  const previousSessionId = sessionId() || fallbackSessionId();
  const data = await apiJson('/api/new-game', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({session_id: previousSessionId})
  });
  currentSessionId = data.session_id || previousSessionId;
  pendingUserMessage = null;
  renderMessages(data.messages || []);
  renderState(data.state_snapshot || {});
  await loadSessions();
  resetSidePanels();
  renderDebug({new_game: {session_id: data.session_id || sessionId()}});
  updateSessionIndicator();
  jumpToConversationEnd();
}

async function deleteSession(targetSessionId = sessionId()) {
  const current = targetSessionId;
  const activeBeforeDelete = sessionId();
  const data = await apiJson('/api/delete-session', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({session_id: current})
  });
  const next = (data.sessions || []).find(item => !item.replay)?.session_id || '';
  if (current === activeBeforeDelete) {
    currentSessionId = next;
  }
  await loadSessions();
  if (current === activeBeforeDelete) {
    if (next) {
      await loadHistory();
      await loadState();
      jumpToConversationEnd();
    } else {
      renderMessages([]);
      renderState({});
    }
    resetSidePanels();
    renderDebug({session_deleted: {session_id: current, next_session: next, deleted_paths: data.deleted_paths || []}});
    updateSessionIndicator();
  }
}

composer.addEventListener('submit', async (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  const originalText = input.value;
  const submitButton = composer.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  setStatus('发送中...', 'working');
  const clientTurnId = (pendingClientTurnId && text === pendingUserMessage)
    ? pendingClientTurnId
    : `web-${Date.now()}`;
  pendingClientTurnId = clientTurnId;
  pendingUserMessage = text;
  input.value = '';
  shouldStickToBottom = true;
  renderMessages(lastHistoryItems);
  scrollToLatest({ smooth: false });
  try {
    const data = await runStage('提交消息', () => apiJson('/api/message', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        session_id: sessionId(),
        text,
        client_turn_id: clientTurnId,
        meta: {source: 'web', debug: webConfig.default_debug}
      })
    }));
    if (!data || typeof data !== 'object') {
      throw new Error('提交消息失败：后端返回空响应');
    }
    if (!('reply' in data)) {
      throw new Error('提交消息失败：后端响应缺少 reply');
    }
    pendingClientTurnId = null;
    pendingUserMessage = null;
    shouldStickToBottom = true;
    await runStage('刷新历史', () => loadHistory());
    await runStage('渲染状态', () => renderState(data.state_snapshot || {}));
    renderWorldCheck(data.world_check || null);
    await runStage('加载记忆', () => loadMemory());
    await runStage('渲染角色卡', () => renderCharacterCard(data.character_card || lastCharacterCard));
    await runStage('渲染调试信息', () => renderDebug(data.debug || null));
    await runStage('更新会话指示器', () => updateSessionIndicator());
    if (shouldStickToBottom) {
      scrollToLatest({ smooth: false });
    }
    setStatus('已更新', 'ok');
  } catch (err) {
    console.error('message submit failed', err);
    pendingUserMessage = text;
    input.value = originalText;
    renderMessages(lastHistoryItems);
    setStatus(`发送失败：${err?.message || err}`, 'error');
  } finally {
    submitButton.disabled = false;
  }
});

input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    composer.requestSubmit();
  }
});

regenerateBtn.addEventListener('click', async () => {
  setStatus('重新生成中...', 'working');
  try {
    await regenerateLast();
    setStatus('已重新生成', 'ok');
  } catch (err) {
    setStatus(`错误：${err.message}`, 'error');
  }
});

messagesEl.addEventListener('scroll', () => {
  shouldStickToBottom = isNearBottom();
  if (!shouldStickToBottom && messagesEl.scrollTop <= 24) {
    historyRevealAllowed = true;
  }
  updateHistoryToolbarVisibility();
});

settingsBtn?.addEventListener('click', () => {
  if (settingsPanel?.dataset.open === 'true') {
    closeSettings();
  } else {
    openSettings();
  }
});

brandSettingsTrigger?.addEventListener('click', (event) => {
  event.preventDefault();
  event.stopPropagation();
  openSettings('connection');
});

brandSettingsTrigger?.addEventListener('keydown', (event) => {
  if (event.key !== 'Enter' && event.key !== ' ') return;
  event.preventDefault();
  openSettings('connection');
});

mobileSessionToggle?.addEventListener('click', (event) => {
  event.preventDefault();
  event.stopPropagation();
  toggleMobileSessionDock();
});

mobileSessionMenu?.addEventListener('click', (event) => {
  event.stopPropagation();
});

document.addEventListener('click', (event) => {
  const target = event.target;
  if (target instanceof Node && mobileSessionMenu?.contains(target)) return;
  toggleMobileSessionDock(false);
});

settingsCloseBtn?.addEventListener('click', closeSettings);
settingsBackdrop?.addEventListener('click', closeSettings);

// Settings Tab Navigation
(function initSettingsTabs() {
  const tabBtns = document.querySelectorAll('.settings-tabs .settings-tab-btn');
  const tabPanels = document.querySelectorAll('.settings-tab-panel');
  tabBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.tab;
      tabBtns.forEach((b) => {
        b.setAttribute('aria-selected', 'false');
      });
      tabPanels.forEach((p) => {
        p.dataset.active = 'false';
      });
      btn.setAttribute('aria-selected', 'true');
      const panel = document.querySelector(`.settings-tab-panel[data-tab-panel="${target}"]`);
      if (panel) panel.dataset.active = 'true';
    });
  });
})();

// ── Threadloom Worlds: World Check + World Bible ───────────────────────────
const worldCheckView = document.getElementById('worldCheckView');
const worldBibleView = document.getElementById('worldBibleView');
const worldBibleMeta = document.getElementById('worldBibleMeta');
const worldBibleLockBtn = document.getElementById('worldBibleLockBtn');
const worldBibleEditBtn = document.getElementById('worldBibleEditBtn');
const worldBibleRebuildBtn = document.getElementById('worldBibleRebuildBtn');
const worldBibleEditActions = document.getElementById('worldBibleEditActions');
const worldBibleSaveBtn = document.getElementById('worldBibleSaveBtn');
const worldBibleCancelBtn = document.getElementById('worldBibleCancelBtn');

const WORLD_SECTION_LABELS = {
  geography: 'Geography',
  factions: 'Factions',
  social_system: 'Social system',
  tech_supernatural_limits: 'Tech & supernatural limits',
  economy_resources: 'Economy & resources',
  customs: 'Customs & daily life',
  taboos: 'Taboos & laws',
  era_feel: 'Era & feel',
};
const WORLD_SOURCE_LABELS = { card: 'card', inferred: 'Nemotron', user: 'you' };
const WORLD_VERDICT_LABELS = {
  allowed: 'In-world',
  allowed_with_cost: 'Allowed, with a cost',
  out_of_world: 'Out of world',
};

let worldBible = null;
let worldBibleEditing = false;
let lastWorldCheck = null;

function worldEl(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function buildWorldCheckDetails(check) {
  const box = worldEl('div', 'world-check-details');
  const rows = [
    ['Rule', check.rule],
    ['Cost', check.verdict === 'allowed_with_cost' ? check.cost : ''],
    ['Narrator hint', check.narrator_hint],
  ];
  for (const [label, value] of rows) {
    if (!value) continue;
    const row = worldEl('div', 'world-check-row');
    row.appendChild(worldEl('span', 'world-check-key', label));
    row.appendChild(worldEl('span', 'world-check-val', value));
    box.appendChild(row);
  }
  const meta = [check.model ? check.model.split('/').pop() : '', check.latency_ms ? `${(check.latency_ms / 1000).toFixed(1)}s` : '']
    .filter(Boolean).join(' · ');
  if (meta) box.appendChild(worldEl('div', 'world-check-meta', meta));
  return box;
}

// Per-message chip under an assistant reply. Collapsed by default.
function buildWorldCheckChip(check) {
  if (!check || !check.ran || !check.verdict) return null;
  const details = worldEl('details', `world-check-chip verdict-${check.verdict}`);
  const summary = worldEl('summary', '');
  summary.appendChild(worldEl('span', 'material-symbols-outlined world-check-icon', check.verdict === 'allowed' ? 'check_circle' : (check.verdict === 'out_of_world' ? 'block' : 'balance')));
  summary.appendChild(worldEl('span', '', `World Check · ${WORLD_VERDICT_LABELS[check.verdict] || check.verdict}`));
  details.appendChild(summary);
  details.appendChild(buildWorldCheckDetails(check));
  return details;
}

function latestWorldCheckFromHistory(items) {
  for (let idx = (items || []).length - 1; idx >= 0; idx--) {
    const item = items[idx];
    if (item && item.role === 'assistant') return item.world_check || null;
  }
  return null;
}

function renderWorldCheck(check) {
  // A fresh turn result wins; otherwise read the latest reply in this session's history.
  lastWorldCheck = (check && check.status) ? check : latestWorldCheckFromHistory(lastHistoryItems);
  if (!worldCheckView) return;
  worldCheckView.innerHTML = '';
  const current = lastWorldCheck;
  const title = worldEl('div', 'world-check-title', 'Last World Check');
  worldCheckView.appendChild(title);
  if (!current || !current.ran) {
    let note = 'No check yet this session. Each turn, Nemotron tests your action against the World Bible.';
    if (current && current.status && current.status.startsWith('skipped:no_world_bible')) note = 'No World Bible for this character yet.';
    else if (current && current.status && current.status.startsWith('error')) note = 'Last check failed; the turn ran without it.';
    worldCheckView.appendChild(worldEl('p', 'world-empty', note));
    return;
  }
  const badge = worldEl('div', `world-verdict verdict-${current.verdict}`, WORLD_VERDICT_LABELS[current.verdict] || current.verdict);
  worldCheckView.appendChild(badge);
  worldCheckView.appendChild(buildWorldCheckDetails(current));
}

function renderWorldBible() {
  if (!worldBibleView) return;
  worldBibleView.innerHTML = '';
  const bible = worldBible;
  const hasBible = !!(bible && bible.sections);
  if (worldBibleEditBtn) worldBibleEditBtn.hidden = !hasBible || worldBibleEditing;
  if (worldBibleLockBtn) {
    worldBibleLockBtn.hidden = !hasBible || worldBibleEditing;
    worldBibleLockBtn.textContent = bible?.locked ? '已锁定 · 解锁' : '锁定';
    worldBibleLockBtn.title = bible?.locked ? 'Locked: re-import will not overwrite it' : 'Lock so re-import keeps this bible';
  }
  if (worldBibleRebuildBtn) worldBibleRebuildBtn.hidden = worldBibleEditing;
  if (worldBibleEditActions) worldBibleEditActions.hidden = !worldBibleEditing;
  if (worldBibleMeta) {
    if (!hasBible) {
      worldBibleMeta.textContent = '';
    } else {
      const counts = bible.counts || {};
      const parts = [`${counts.card || 0} from card`, `${counts.inferred || 0} by Nemotron`];
      if (counts.user) parts.push(`${counts.user} by you`);
      if (bible.setting_type) parts.push(bible.setting_type);
      const refs = Array.isArray(bible.research) ? bible.research : [];
      if (refs.length) {
        const cited = refs.filter(note => note.cited).length;
        const mode = bible.research_plan?.mode === 'analog' && bible.research_plan?.analog
          ? ` (ref: ${bible.research_plan.analog})` : '';
        parts.push(`${cited}/${refs.length} web sources via Tavily${mode}`);
      }
      worldBibleMeta.textContent = parts.join(' · ');
    }
  }
  if (!hasBible) {
    worldBibleView.appendChild(worldEl('p', 'world-empty', '还没有世界设定。导入角色卡时会自动生成，也可以点“重新生成”。'));
    return;
  }
  for (const [key, label] of Object.entries(WORLD_SECTION_LABELS)) {
    const entries = Array.isArray(bible.sections[key]) ? bible.sections[key] : [];
    if (!entries.length && !worldBibleEditing) continue;
    const group = worldEl('details', 'world-section');
    group.dataset.section = key;
    if (worldBibleEditing || key === 'taboos' || key === 'tech_supernatural_limits') group.open = true;
    group.appendChild(worldEl('summary', 'world-section-title', `${label} (${entries.length})`));
    const list = worldEl('div', 'world-entries');
    for (const entry of entries) list.appendChild(buildWorldEntry(entry));
    group.appendChild(list);
    if (worldBibleEditing) {
      const addBtn = worldEl('button', 'subtle-btn world-add-btn', '+ 添加一条');
      addBtn.type = 'button';
      addBtn.addEventListener('click', () => list.appendChild(buildWorldEntry({ text: '', source: 'user' }, { focus: true })));
      group.appendChild(addBtn);
    }
    worldBibleView.appendChild(group);
  }
}

function buildWorldEntry(entry, { focus = false } = {}) {
  const row = worldEl('div', `world-entry source-${entry.source || 'inferred'}`);
  if (entry.id) row.dataset.id = entry.id;
  const tag = worldEl('span', 'world-source', WORLD_SOURCE_LABELS[entry.source] || entry.source || '');
  if (entry.edited) tag.textContent += ' · edited';
  if (worldBibleEditing) {
    const area = worldEl('textarea', 'world-entry-input');
    area.rows = 2;
    area.maxLength = 600;
    area.value = entry.text || '';
    const del = worldEl('button', 'icon-btn subtle world-del-btn');
    del.type = 'button';
    del.title = '删除';
    del.appendChild(worldEl('span', 'material-symbols-outlined', 'delete'));
    del.addEventListener('click', () => row.remove());
    row.appendChild(tag);
    row.appendChild(area);
    row.appendChild(del);
    if (focus) setTimeout(() => area.focus(), 0);
  } else {
    row.appendChild(tag);
    const text = worldEl('span', 'world-entry-text', entry.text || '');
    if (entry.region) text.prepend(worldEl('span', 'world-region', entry.region));
    else if (entry.source === 'card' && entry.title) text.prepend(worldEl('span', 'world-region', entry.title));
    const notes = Array.isArray(worldBible?.research) ? worldBible.research : [];
    for (const refId of (Array.isArray(entry.refs) ? entry.refs : [])) {
      const note = notes.find(item => item.id === refId);
      if (!note || !/^https?:\/\//.test(note.url || '')) continue;
      const link = worldEl('a', 'world-ref', refId);
      link.href = note.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.title = note.title || note.url;
      text.appendChild(link);
    }
    row.appendChild(text);
  }
  return row;
}

function collectWorldBibleEdits() {
  const sections = {};
  for (const key of Object.keys(WORLD_SECTION_LABELS)) sections[key] = [];
  worldBibleView?.querySelectorAll('.world-section').forEach(group => {
    const key = group.dataset.section;
    group.querySelectorAll('.world-entry').forEach(row => {
      const text = row.querySelector('.world-entry-input')?.value.trim() || '';
      if (!text) return;
      sections[key].push(row.dataset.id ? { id: row.dataset.id, text } : { text });
    });
  });
  return sections;
}

async function loadWorldBible() {
  try {
    const data = await apiJson('/api/world-bible');
    worldBible = data.world_bible || null;
  } catch (err) {
    console.warn('world bible load failed', err);
    worldBible = null;
  }
  if (!worldBibleEditing) renderWorldBible();
}

worldBibleEditBtn?.addEventListener('click', () => {
  worldBibleEditing = true;
  renderWorldBible();
});

worldBibleCancelBtn?.addEventListener('click', () => {
  worldBibleEditing = false;
  renderWorldBible();
});

worldBibleSaveBtn?.addEventListener('click', async () => {
  worldBibleSaveBtn.disabled = true;
  try {
    const data = await apiJson('/api/world-bible', {
      method: 'POST',
      body: JSON.stringify({ sections: collectWorldBibleEdits() }),
    });
    worldBible = data.world_bible || worldBible;
    worldBibleEditing = false;
    renderWorldBible();
    setStatus('世界设定已保存并锁定', 'ok');
  } catch (err) {
    setStatus(`保存失败：${err.message}`, 'error');
  } finally {
    worldBibleSaveBtn.disabled = false;
  }
});

worldBibleLockBtn?.addEventListener('click', async () => {
  worldBibleLockBtn.disabled = true;
  try {
    const data = await apiJson('/api/world-bible', {
      method: 'POST',
      body: JSON.stringify({ locked: !worldBible?.locked }),
    });
    worldBible = data.world_bible || worldBible;
    renderWorldBible();
  } catch (err) {
    setStatus(`操作失败：${err.message}`, 'error');
  } finally {
    worldBibleLockBtn.disabled = false;
  }
});

worldBibleRebuildBtn?.addEventListener('click', async () => {
  const warning = worldBible?.locked
    ? '世界设定已锁定。重新生成会丢弃你的编辑，并调用一次 Nemotron Ultra。继续？'
    : '用 Nemotron Ultra 重新生成世界设定（约 10 秒）？';
  if (!window.confirm(warning)) return;
  worldBibleRebuildBtn.disabled = true;
  setStatus('正在生成世界设定...', 'working');
  try {
    const data = await apiJson('/api/world-bible/rebuild', {
      method: 'POST',
      body: JSON.stringify({ force: true }),
    });
    worldBible = data.world_bible || null;
    renderWorldBible();
    const llm = worldBible?.status?.llm || '';
    setStatus(llm === 'ok' ? '世界设定已更新' : `已生成（仅卡片内容，${llm || 'no LLM'}）`, llm === 'ok' ? 'ok' : 'info');
  } catch (err) {
    setStatus(`生成失败：${err.message}`, 'error');
  } finally {
    worldBibleRebuildBtn.disabled = false;
  }
});

function openDebugPanel() {
  if (debugFloatPanel) {
    debugFloatPanel.dataset.open = 'true';
    debugFloatPanel.setAttribute('aria-hidden', 'false');
  }
  if (debugBackdrop) debugBackdrop.hidden = false;
  loadMemory();
  renderWorldCheck();
  loadWorldBible();
}

function closeDebugPanel() {
  if (debugFloatPanel) {
    debugFloatPanel.dataset.open = 'false';
    debugFloatPanel.setAttribute('aria-hidden', 'true');
  }
  if (debugBackdrop) debugBackdrop.hidden = true;
  stopMemoryPolling();
}

debugToggleBtn?.addEventListener('click', () => {
  if (debugFloatPanel?.dataset.open === 'true') closeDebugPanel();
  else openDebugPanel();
});
debugCloseBtn?.addEventListener('click', closeDebugPanel);
debugBackdrop?.addEventListener('click', closeDebugPanel);

// 状态编辑表单交互
editStateBtn?.addEventListener('click', () => {
  if (!currentMemoryData?.state) return;
  const s = currentMemoryData.state;
  document.getElementById('stateEditTime').value = s.time || '';
  document.getElementById('stateEditLocation').value = s.location || '';
  document.getElementById('stateEditOnstage').value = (s.onstage || []).join(', ');
  document.getElementById('stateEditGoal').value = s.goal || '';
  document.getElementById('stateEditRisks').value = (s.risks || []).join('\n');
  document.getElementById('stateEditItems').value = JSON.stringify(s.items || [], null, 2);
  document.getElementById('stateEditSecrets').value = JSON.stringify(s.secrets || [], null, 2);
  stateViewEl.hidden = true;
  editStateBtn.hidden = true;
  stateEditForm.hidden = false;
});

cancelStateEditBtn?.addEventListener('click', () => {
  stateEditForm.hidden = true;
  stateViewEl.hidden = false;
  editStateBtn.hidden = false;
});

stateEditForm?.addEventListener('submit', async (e) => {
  e.preventDefault();
  let items = [];
  let secrets = [];
  try {
    const rawItems = document.getElementById('stateEditItems').value.trim();
    if (rawItems) {
      const parsed = JSON.parse(rawItems);
      items = Array.isArray(parsed) ? parsed : [parsed];
    }
  } catch (err) {
    alert('重要物品 JSON 格式错误: ' + err.message);
    return;
  }
  try {
    const rawSecrets = document.getElementById('stateEditSecrets').value.trim();
    if (rawSecrets) {
      const parsed = JSON.parse(rawSecrets);
      secrets = Array.isArray(parsed) ? parsed : [parsed];
    }
  } catch (err) {
    alert('秘密与知情 JSON 格式错误: ' + err.message);
    return;
  }

  const onstageStr = document.getElementById('stateEditOnstage').value;
  const onstage = onstageStr.split(/[,，]/).map(s => s.trim()).filter(Boolean);
  const risksStr = document.getElementById('stateEditRisks').value;
  const risks = risksStr.split('\n').map(s => s.trim()).filter(Boolean);

  const updatedState = {
    time: document.getElementById('stateEditTime').value.trim() || '待确认',
    location: document.getElementById('stateEditLocation').value.trim() || '待确认',
    onstage,
    goal: document.getElementById('stateEditGoal').value.trim() || '待确认',
    risks,
    items,
    secrets,
  };

  try {
    await apiJson('/api/memory/state', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId(), state: updatedState }),
    });
    stateEditForm.hidden = true;
    stateViewEl.hidden = false;
    editStateBtn.hidden = false;
    await loadMemory();
  } catch (err) {
    alert('保存状态失败: ' + err.message);
  }
});
sessionAuditBtn?.addEventListener('click', async () => {
  sessionAuditBtn.disabled = true;
  setStatus('Session 审计中...', 'working');
  if (sessionAuditNote) {
    sessionAuditNote.textContent = '审计中...';
    sessionAuditNote.dataset.kind = '';
  }
  try {
    const data = await runSessionAudit();
    applyWebConfig(data.web || {});
    renderSessionAudit(data.audit);
    if (sessionAuditNote) {
      const severity = data.audit?.severity || 'unknown';
      sessionAuditNote.textContent = `审计完成：${severity}`;
      sessionAuditNote.dataset.kind = severity === 'ok' ? 'ok' : (severity === 'critical' ? 'error' : 'warning');
    }
    setStatus('Session 审计完成', 'ok');
  } catch (err) {
    if (sessionAuditNote) {
      sessionAuditNote.textContent = err.message;
      sessionAuditNote.dataset.kind = 'error';
    }
    setStatus(`审计失败：${err.message}`, 'error');
  } finally {
    sessionAuditBtn.disabled = false;
  }
});

saveSiteConfigBtn?.addEventListener('click', async () => {
  try {
    await saveSiteConfig();
  } catch (err) {
    setStatus(`错误：${err.message}`, 'error');
    if (siteStatusNote) {
      siteStatusNote.textContent = err.message;
      siteStatusNote.dataset.kind = 'error';
    }
  }
});

discoverSiteModelsBtn?.addEventListener('click', async () => {
  try {
    await discoverSiteModels();
  } catch (err) {
    setStatus(`错误：${err.message}`, 'error');
    if (siteStatusNote) {
      siteStatusNote.textContent = err.message;
      siteStatusNote.dataset.kind = 'error';
    }
  }
});

saveModelConfigBtn?.addEventListener('click', async () => {
  try {
    await saveModelRuntimeConfig();
  } catch (err) {
    if (modelConfigNote) {
      modelConfigNote.textContent = err.message;
      modelConfigNote.dataset.kind = 'error';
    }
  }
});

editNarratorPresetBtn?.addEventListener('click', async () => {
  try {
    await openNarratorPresetEditor();
  } catch (err) {
    if (modelConfigNote) {
      modelConfigNote.textContent = err.message;
      modelConfigNote.dataset.kind = 'error';
    }
  }
});

deleteNarratorPresetBtn?.addEventListener('click', async () => {
  try {
    await deleteSelectedNarratorPreset();
    if (modelConfigNote) {
      modelConfigNote.textContent = '叙事预设已删除';
      modelConfigNote.dataset.kind = 'ok';
    }
  } catch (err) {
    if (modelConfigNote) {
      modelConfigNote.textContent = err.message;
      modelConfigNote.dataset.kind = 'error';
    }
  }
});

narratorPresetSelect?.addEventListener('change', () => {
  if (modelConfigNote) {
    modelConfigNote.textContent = '预设已切换，点击“保存模型配置”后生效。';
    modelConfigNote.dataset.kind = '';
  }
});

editBaseUserProfileBtn?.addEventListener('click', () => {
  openProfileEditor('base', '维护基础设定', '当前用户基础设定（统一 JSON）', userProfile, {
    sourceText: userProfileSourceText,
    promptPreview: userProfilePromptPreview,
  });
});

editCharacterProfileOverrideBtn?.addEventListener('click', async () => {
  try {
    await loadCharacterProfileOverride();
    openProfileEditor('override', '维护当前角色卡强化设定', '当前角色卡强化设定（统一 JSON）', currentCharacterProfileOverride, {
      sourceText: currentCharacterProfileOverrideSourceText,
      promptPreview: currentCharacterProfileOverridePromptPreview,
    });
  } catch (err) {
    if (userProfileNote) {
      userProfileNote.textContent = err.message;
      userProfileNote.dataset.kind = 'error';
    }
  }
});

uploadUserAvatarBtn?.addEventListener('click', () => {
  userAvatarFileInput?.click();
});

userAvatarFileInput?.addEventListener('change', async () => {
  try {
    await uploadUserAvatar();
    if (userProfileNote) {
      userProfileNote.textContent = '用户头像已上传';
      userProfileNote.dataset.kind = 'ok';
    }
    renderMessages(lastHistoryItems);
    setStatus('用户头像已上传', 'ok');
  } catch (err) {
    if (userProfileNote) {
      userProfileNote.textContent = err.message;
      userProfileNote.dataset.kind = 'error';
    }
    setStatus(`错误：${err.message}`, 'error');
  }
});

deleteUserAvatarBtn?.addEventListener('click', async () => {
  try {
    await deleteUserAvatar();
    if (userProfileNote) {
      userProfileNote.textContent = '用户头像已删除';
      userProfileNote.dataset.kind = 'ok';
    }
    renderMessages(lastHistoryItems);
    setStatus('用户头像已删除', 'ok');
  } catch (err) {
    if (userProfileNote) {
      userProfileNote.textContent = err.message;
      userProfileNote.dataset.kind = 'error';
    }
    setStatus(`错误：${err.message}`, 'error');
  }
});

loadEarlierBtn?.addEventListener('click', async () => {
  try {
    await loadEarlierHistory();
  } catch (err) {
    setStatus(`错误：${err.message}`, 'error');
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    closeSettings();
    closeDebugPanel();
    toggleSessionDock(false);
    toggleMobileSessionDock(false);
  }
});

characterSelectEl?.addEventListener('change', async (e) => {
  try {
    setStatus('切换角色卡中...', 'working');
    await selectCharacter(e.target.value);
    setStatus('角色卡已切换', 'ok');
  } catch (err) {
    setStatus(`错误：${err.message}`, 'error');
  }
});

settingsCharacterSelectEl?.addEventListener('change', async (e) => {
  try {
    setStatus('切换角色卡中...', 'working');
    await selectCharacter(e.target.value);
    closeSettings();
    setStatus('角色卡已切换', 'ok');
  } catch (err) {
    setStatus(`错误：${err.message}`, 'error');
  }
});

profileEditorSaveBtn?.addEventListener('click', async () => {
  try {
    if (profileEditorMode === 'base') {
      await saveUserProfile();
      if (userProfileNote) {
        userProfileNote.textContent = '基础设定已保存';
        userProfileNote.dataset.kind = 'ok';
      }
      renderMessages(lastHistoryItems);
    } else if (profileEditorMode === 'override') {
      await saveCharacterProfileDraft();
      await loadCharacterProfileOverride();
      setStatus('当前卡强化设定已保存', 'ok');
      if (userProfileNote) {
        userProfileNote.textContent = '当前卡强化设定已保存';
        userProfileNote.dataset.kind = 'ok';
      }
    } else if (profileEditorMode === 'preset') {
      await saveNarratorPresetEditor();
      setStatus('叙事预设已保存', 'ok');
      if (modelConfigNote) {
        modelConfigNote.textContent = '叙事预设已保存';
        modelConfigNote.dataset.kind = 'ok';
      }
    }
    closeProfileEditor();
  } catch (err) {
    if (profileEditorNote) {
      profileEditorNote.textContent = err.message;
      profileEditorNote.dataset.kind = 'error';
    }
  }
});

profileEditorCancelBtn?.addEventListener('click', closeProfileEditor);
profileEditorCloseBtn?.addEventListener('click', closeProfileEditor);
profileEditorBackdrop?.addEventListener('click', closeProfileEditor);

profileEditorNormalizeBtn?.addEventListener('click', async () => {
  try {
    profileEditorNormalizeBtn.disabled = true;
    if (profileEditorNote) {
      profileEditorNote.textContent = '正在调用状态提取模型整理设定...';
      profileEditorNote.dataset.kind = '';
    }
    await normalizeProfileSourceText();
    if (profileEditorNote) {
      profileEditorNote.textContent = '已整理为统一 JSON，请检查后保存。';
      profileEditorNote.dataset.kind = 'ok';
    }
  } catch (err) {
    if (profileEditorNote) {
      profileEditorNote.textContent = err.message;
      profileEditorNote.dataset.kind = 'error';
    }
  } finally {
    profileEditorNormalizeBtn.disabled = false;
  }
});

profileEditorPreviewBtn?.addEventListener('click', async () => {
  try {
    await refreshProfilePromptPreview();
    if (profileEditorNote) {
      profileEditorNote.textContent = '注入预览已刷新。';
      profileEditorNote.dataset.kind = 'ok';
    }
  } catch (err) {
    if (profileEditorNote) {
      profileEditorNote.textContent = err.message;
      profileEditorNote.dataset.kind = 'error';
    }
  }
});

charWizardStartBtn?.addEventListener('click', () => {
  if (charWizardStep1) charWizardStep1.hidden = true;
  if (charWizardStep2) charWizardStep2.hidden = false;
});

charWizardCancelBtn?.addEventListener('click', () => {
  if (charWizardStep2) charWizardStep2.hidden = true;
  if (charWizardStep1) charWizardStep1.hidden = false;
  if (characterImportFileInput) characterImportFileInput.value = '';
  if (characterImportNameInput) characterImportNameInput.value = '';
});

importCharacterBtn?.addEventListener('click', async () => {
  try {
    if (characterImportNote) {
      characterImportNote.textContent = '导入中...';
      characterImportNote.dataset.kind = '';
    }
    await importCharacterCard();
    if (characterImportNote) {
      characterImportNote.textContent = '角色卡已导入并切换';
      characterImportNote.dataset.kind = 'ok';
    }
    if (charWizardStep2) charWizardStep2.hidden = true;
    setStatus('角色卡已导入', 'ok');
  } catch (err) {
    if (characterImportNote) {
      characterImportNote.textContent = err.message;
      characterImportNote.dataset.kind = 'error';
    }
    setStatus(`错误：${err.message}`, 'error');
  }
});

saveCharacterProfileDraftBtn?.addEventListener('click', async () => {
  try {
    await saveCharacterProfileDraft();
    setStatus('主角设定已保存', 'ok');
  } catch (err) {
    if (characterProfileDraftNote) {
      characterProfileDraftNote.textContent = err.message;
      characterProfileDraftNote.dataset.kind = 'error';
    }
    setStatus(`错误：${err.message}`, 'error');
  }
});

skipCharacterProfileDraftBtn?.addEventListener('click', () => {
  hideCharacterProfileDraft();
  setStatus('已跳过本次主角设定补充', 'ok');
});

/* --- 聊天记录导入 --- */

chatWizardStartBtn?.addEventListener('click', () => {
  if (chatWizardStep1) chatWizardStep1.hidden = true;
  if (chatWizardStep2) chatWizardStep2.hidden = false;
});

chatWizardCancelBtn?.addEventListener('click', () => {
  if (chatWizardStep2) chatWizardStep2.hidden = true;
  if (chatWizardStep1) chatWizardStep1.hidden = false;
  if (chatImportFileInput) chatImportFileInput.value = '';
});

chatWizardBackBtn?.addEventListener('click', () => {
  if (chatWizardStep3) chatWizardStep3.hidden = true;
  if (chatWizardStep2) chatWizardStep2.hidden = false;
  _chatImportContentB64 = null;
  if (chatImportBtn) chatImportBtn.disabled = true;
});

chatImportPreviewBtn?.addEventListener('click', async () => {
  const file = chatImportFileInput?.files?.[0];
  if (!file) { _chatNote('请先选择 .jsonl 文件', 'error'); return; }
  try {
    _chatNote('校验中...', '');
    chatImportBtn.disabled = true;
    _chatImportContentB64 = null;
    const raw = await _readFileBase64(file);
    const resp = await apiJson('/api/chat/preview', { method: 'POST', body: JSON.stringify({ content_base64: raw }) });
    _chatImportContentB64 = raw;
    const p = chatImportPreview;
    if (p) {
      p.hidden = false;
      const ok = resp.match;
      p.dataset.kind = ok ? 'ok' : 'warning';
      p.textContent = '';
      const _ic = document.createElement('b'); _ic.textContent = resp.inferred_character || '未知';
      const _ec = document.createElement('b'); _ec.textContent = resp.expected_character || '当前角色';
      p.append('角色名：', _ic, ' | 期望：', _ec,
        ` | 消息：${resp.message_count || 0} 条${ok ? ' ✓ 匹配' : ' ⚠ 不匹配（名称不一致）'}`);
    }
    chatImportBtn.disabled = !resp.match;
    if (chatWizardStep2) chatWizardStep2.hidden = true;
    if (chatWizardStep3) chatWizardStep3.hidden = false;
    _chatNote(resp.match ? '校验通过，可以导入' : '角色名不匹配，请检查', resp.match ? 'ok' : 'warning');
  } catch (err) {
    _chatNote(err.message, 'error');
  }
});

chatImportBtn?.addEventListener('click', async () => {
  if (!_chatImportContentB64) { _chatNote('请先预览检查', 'error'); return; }
  try {
    _chatNote('导入中...', '');
    chatImportBtn.disabled = true;
    const file = chatImportFileInput?.files?.[0];
    const resp = await apiJson('/api/chat/import', {
      method: 'POST',
      body: JSON.stringify({
        content_base64: _chatImportContentB64,
        filename: file?.name || 'imported.jsonl',
      }),
    });
    _chatImportContentB64 = null;
    if (chatImportPreview) chatImportPreview.hidden = true;
    chatImportBtn.disabled = true;
    // Reset wizard to step 1
    if (chatWizardStep3) chatWizardStep3.hidden = true;
    if (chatWizardStep1) chatWizardStep1.hidden = false;
    if (chatImportFileInput) chatImportFileInput.value = '';
    const r = resp.report || {};
    _chatNote(`导入成功：${r.stats?.imported_message_count || 0} 条消息 → 会话 ${r.target_session || ''}`, 'ok');
    setStatus('聊天记录已导入', 'ok');
    await loadSessions();
    if (r.target_session) {
      currentSessionId = r.target_session;
      updateSessionIndicator();
      resetSidePanels();
      await loadHistory();
      await loadState();
      jumpToConversationEnd();
      renderSessionDock();
    }
  } catch (err) {
    chatImportBtn.disabled = false;
    _chatNote(err.message, 'error');
  }
});

function _chatNote(msg, kind) {
  if (chatImportNote) { chatImportNote.textContent = msg; chatImportNote.dataset.kind = kind || ''; }
}

function _readFileBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(new Error('文件读取失败'));
    reader.readAsDataURL(file);
  });
}

async function checkAuth() {
  try {
    const data = await apiJson('/api/auth/me');
    authState.userId = data.user_id || 'default-user';
    authState.role = data.role || 'admin';
    authState.multiUserEnabled = !!data.multi_user_enabled;
    authState.adminHasPassword = !!data.admin_has_password;
    if (data.token) setAuthToken(data.token);
    return data;
  } catch (_err) {
    authState.userId = '';
    authState.role = 'admin';
    authState.multiUserEnabled = false;
    authState.adminHasPassword = false;
    return null;
  }
}

async function runMainBoot() {
  // Self-heal: if the user is in single-user mode, clear any stale token
  // left over from an earlier multi-user session and make sure we are not
  // sitting on the login overlay. checkAuth() has already run by the time
  // we get here so authState is authoritative.
  if (!authState.multiUserEnabled) {
    if (getAuthToken()) clearAuthToken();
  }
  clearClientUserState();
  applyRoleBasedUI();
  setStatus('初始化中...', 'working');
  try {
    resetSidePanels();
    await Promise.all([
      loadSessions(),
      loadCharacters(),
      loadUserProfile(),
      loadSiteConfig(),
      loadModelConfig(),
    ]);
    await loadHistory();
    await loadState();
    hideLoginScreen();
    closeSettings();
    toggleSessionDock(false);
    jumpToConversationEnd();

    const needsSetup = !siteConfig.base_url || siteConfig.status !== 'ready';
    // Only the admin can fix a missing site config; for ordinary users the
    // setup wizard is meaningless because the controls are read-only.
    if (needsSetup && authState.role === 'admin') {
      openSettings('connection');
      const guide = document.getElementById('llmSetupGuide');
      if (guide) guide.hidden = false;
      setStatus('请先配置 LLM 连接', 'warning');
    } else if (needsSetup) {
      setStatus('管理员尚未配置站点连接', 'warning');
    } else {
      setStatus('就绪', 'ok');
    }
  } catch (err) {
    console.error('boot failed', err);
    setStatus(`载入失败：${err?.message || err}`, 'error');
  }
}

// ─────────────────────────────────────────────────────────────
// Multi-user auth + settings glue
// ─────────────────────────────────────────────────────────────

let authToken = '';
try { localStorage.removeItem('tl_session_token'); } catch (_err) {}

const authState = {
  userId: '',
  role: 'admin',
  multiUserEnabled: false,
  adminHasPassword: false,
};

function getAuthToken() {
  return authToken;
}
function setAuthToken(token) {
  authToken = token || '';
}
function clearAuthToken() {
  authToken = '';
}

function clearClientUserState() {
  pendingUserMessage = null;
  lastHistoryItems = [];
  historyHasMore = false;
  historyNextBefore = null;
  isLoadingEarlierHistory = false;
  historyRevealAllowed = false;
  currentSessionId = '';
  sessionItems = [];
  coverLoadToken += 1;
  lastCharacterCard = null;
  lastCharacterCoverUrl = null;
  characterItems = [];
  userProfile = {};
  userProfileSourceText = '';
  userProfilePromptPreview = '';
  userAvatarUrl = null;
  currentCharacterProfileOverride = {};
  currentCharacterProfileOverrideSourceText = '';
  currentCharacterProfileOverridePromptPreview = '';
  profileEditorMode = '';
  presetEditorId = '';
  _chatImportContentB64 = null;
  if (messagesEl) messagesEl.innerHTML = '';
  resetSidePanels();
  renderState({});
  updateSessionIndicator();
  if (profileEditorInput) profileEditorInput.value = '';
  if (profileEditorSourceInput) profileEditorSourceInput.value = '';
  if (profileEditorPreviewInput) profileEditorPreviewInput.value = '';
  if (profileEditorNote) profileEditorNote.textContent = '';
  closeProfileEditor();
  if (chatImportPreview) {
    chatImportPreview.textContent = '';
    chatImportPreview.hidden = true;
  }
  if (chatImportBtn) chatImportBtn.disabled = true;
  if (chatImportFileInput) chatImportFileInput.value = '';
  if (characterImportFileInput) characterImportFileInput.value = '';
  if (characterImportNameInput) characterImportNameInput.value = '';
  if (loginErrorEl) loginErrorEl.textContent = '';
}

const loginScreenEl = document.getElementById('loginScreen');
const appShellEl = document.getElementById('appShell');
const loginFormEl = document.getElementById('loginForm');
const loginUserIdEl = document.getElementById('loginUserId');
const loginPasswordEl = document.getElementById('loginPassword');
const loginErrorEl = document.getElementById('loginError');
const authIndicatorEl = document.getElementById('authIndicator');
const authIndicatorLabelEl = document.getElementById('authIndicatorLabel');
const logoutBtnEl = document.getElementById('logoutBtn');

function showLoginScreen() {
  clearClientUserState();
  if (loginScreenEl) loginScreenEl.hidden = false;
  if (appShellEl) appShellEl.hidden = true;
  if (loginUserIdEl) loginUserIdEl.value = '';
  if (loginPasswordEl) loginPasswordEl.value = '';
  if (loginErrorEl) loginErrorEl.textContent = '';
  if (loginUserIdEl) loginUserIdEl.focus();
}
function hideLoginScreen() {
  if (loginScreenEl) loginScreenEl.hidden = true;
  if (appShellEl) appShellEl.hidden = false;
}

function applyRoleBasedUI() {
  // In single-user mode the admin (default-user) is always implicit, so no
  // login indicator and no role-based gating is necessary.
  if (!authState.multiUserEnabled) {
    if (authIndicatorEl) authIndicatorEl.hidden = false;
    if (authIndicatorLabelEl) authIndicatorLabelEl.textContent = '单用户模式 · default-user';
    if (logoutBtnEl) logoutBtnEl.hidden = true;
    document.querySelectorAll('.admin-only').forEach(el => { el.hidden = false; });
    document.querySelectorAll('[data-admin-disable]').forEach(el => { el.disabled = false; });
    return;
  }
  if (authIndicatorEl) authIndicatorEl.hidden = false;
  if (authIndicatorLabelEl) {
    const tag = authState.role === 'admin' ? '管理员' : '用户';
    authIndicatorLabelEl.textContent = `${tag} · ${authState.userId}`;
  }
  if (logoutBtnEl) logoutBtnEl.hidden = false;

  const isAdmin = authState.role === 'admin';
  document.querySelectorAll('.admin-only').forEach(el => { el.hidden = !isAdmin; });
  document.querySelectorAll('[data-admin-disable]').forEach(el => { el.disabled = !isAdmin; });
  // 站点连接 / provider 是 admin-only 写。普通用户看到只读字段。
  const adminWriteFields = [
    'siteBaseUrlInput', 'siteApiKeyInput', 'siteApiTypeSelect',
    'saveSiteConfigBtn', 'discoverSiteModelsBtn',
  ];
  adminWriteFields.forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    if (el.tagName === 'BUTTON') {
      el.hidden = !isAdmin;
    } else {
      el.disabled = !isAdmin;
      if (!isAdmin) el.classList.add('readonly-input'); else el.classList.remove('readonly-input');
    }
  });
}

if (loginFormEl) {
  loginFormEl.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (loginErrorEl) loginErrorEl.textContent = '';
    const userId = (loginUserIdEl?.value || '').trim();
    const password = loginPasswordEl?.value || '';
    if (!userId || !password) {
      if (loginErrorEl) loginErrorEl.textContent = '请输入用户名和密码';
      return;
    }
    try {
      const data = await apiJson('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ user_id: userId, password }),
      });
      setAuthToken(data.token);
      await checkAuth();
      await runMainBoot();
    } catch (err) {
      if (loginErrorEl) loginErrorEl.textContent = err.message || '登录失败';
    }
  });
}

if (logoutBtnEl) {
  logoutBtnEl.addEventListener('click', async () => {
    try { await apiJson('/api/auth/logout', { method: 'POST', body: '{}' }); } catch (_e) {}
    clearAuthToken();
    clearClientUserState();
    showLoginScreen();
  });
}

// ── Change-password ─────────────────────────────────────────
const changePasswordFormEl = document.getElementById('changePasswordForm');
const changePasswordOldEl = document.getElementById('changePasswordOld');
const changePasswordNewEl = document.getElementById('changePasswordNew');
const changePasswordConfirmEl = document.getElementById('changePasswordConfirm');
const changePasswordNoteEl = document.getElementById('changePasswordNote');

if (changePasswordFormEl) {
  changePasswordFormEl.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (changePasswordNoteEl) changePasswordNoteEl.textContent = '';
    const oldPwd = changePasswordOldEl?.value || '';
    const newPwd = changePasswordNewEl?.value || '';
    const confirmPwd = changePasswordConfirmEl?.value || '';
    if (newPwd !== confirmPwd) {
      if (changePasswordNoteEl) changePasswordNoteEl.textContent = '两次输入的新密码不一致';
      return;
    }
    if (newPwd.length < 12) {
      if (changePasswordNoteEl) changePasswordNoteEl.textContent = '新密码至少需要 12 个字符';
      return;
    }
    try {
      await apiJson('/api/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ old_password: oldPwd, new_password: newPwd }),
      });
      if (changePasswordNoteEl) changePasswordNoteEl.textContent = '密码已更新；其他设备已被注销。';
      changePasswordFormEl.reset();
    } catch (err) {
      if (changePasswordNoteEl) changePasswordNoteEl.textContent = err.message || '更新失败';
    }
  });
}

// ── Multi-user toggle wizard ────────────────────────────────
const multiUserToggleBtnEl = document.getElementById('multiUserToggleBtn');
const multiUserNoteEl = document.getElementById('multiUserNote');

function renderMultiUserStatus() {
  if (!multiUserToggleBtnEl) return;
  multiUserToggleBtnEl.checked = !!authState.multiUserEnabled;
}

async function silentReLogin(password) {
  try {
    const data = await apiJson('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ user_id: 'default-user', password }),
    });
    setAuthToken(data.token);
    await checkAuth();
    return true;
  } catch (err) {
    console.warn('silent re-login failed', err);
    return false;
  }
}

// ── Password modal (replaces window.prompt) ────────────────
const passwordPromptBackdrop = document.getElementById('passwordPromptBackdrop');
const passwordPromptModal = document.getElementById('passwordPromptModal');
const passwordPromptForm = document.getElementById('passwordPromptForm');
const passwordPromptTitle = document.getElementById('passwordPromptTitle');
const passwordPromptHint = document.getElementById('passwordPromptHint');
const passwordPromptInput1 = document.getElementById('passwordPromptInput1');
const passwordPromptInput2 = document.getElementById('passwordPromptInput2');
const passwordPromptField2 = document.getElementById('passwordPromptField2');
const passwordPromptLabel1 = document.getElementById('passwordPromptLabel1');
const passwordPromptLabel2 = document.getElementById('passwordPromptLabel2');
const passwordPromptError = document.getElementById('passwordPromptError');
const passwordPromptCancelBtn = document.getElementById('passwordPromptCancelBtn');

let _activePasswordPrompt = null;

function showPasswordPrompt({ title, hint, label1 = '密码', label2 = '', requireConfirm = false, minLength = 0 }) {
  return new Promise((resolve) => {
    if (_activePasswordPrompt) {
      _activePasswordPrompt(null);
      _activePasswordPrompt = null;
    }
    if (passwordPromptTitle) passwordPromptTitle.textContent = title || '输入密码';
    if (passwordPromptHint) passwordPromptHint.textContent = hint || '';
    if (passwordPromptLabel1) passwordPromptLabel1.textContent = label1;
    if (passwordPromptLabel2) passwordPromptLabel2.textContent = label2 || '确认密码';
    if (passwordPromptInput1) passwordPromptInput1.value = '';
    if (passwordPromptInput2) passwordPromptInput2.value = '';
    if (passwordPromptError) passwordPromptError.textContent = '';
    if (passwordPromptField2) {
      passwordPromptField2.hidden = !requireConfirm;
    }
    if (passwordPromptInput2) {
      passwordPromptInput2.required = Boolean(requireConfirm);
    }
    if (passwordPromptBackdrop) passwordPromptBackdrop.hidden = false;
    if (passwordPromptModal) passwordPromptModal.hidden = false;
    setTimeout(() => passwordPromptInput1?.focus(), 0);
    _activePasswordPrompt = (value) => {
      if (passwordPromptBackdrop) passwordPromptBackdrop.hidden = true;
      if (passwordPromptModal) passwordPromptModal.hidden = true;
      _activePasswordPrompt = null;
      resolve(value);
    };
    passwordPromptForm._validateAndSubmit = () => {
      const pwd1 = passwordPromptInput1?.value || '';
      const pwd2 = passwordPromptInput2?.value || '';
      if (!pwd1) {
        if (passwordPromptError) passwordPromptError.textContent = '密码不能为空';
        return;
      }
      if (minLength && pwd1.length < minLength) {
        if (passwordPromptError) passwordPromptError.textContent = `密码至少需要 ${minLength} 位`;
        return;
      }
      if (requireConfirm && pwd1 !== pwd2) {
        if (passwordPromptError) passwordPromptError.textContent = '两次输入不一致';
        return;
      }
      if (_activePasswordPrompt) _activePasswordPrompt(pwd1);
    };
  });
}

if (passwordPromptForm) {
  passwordPromptForm.addEventListener('submit', (event) => {
    event.preventDefault();
    if (typeof passwordPromptForm._validateAndSubmit === 'function') {
      passwordPromptForm._validateAndSubmit();
    }
  });
}
if (passwordPromptCancelBtn) {
  passwordPromptCancelBtn.addEventListener('click', () => {
    if (_activePasswordPrompt) _activePasswordPrompt(null);
  });
}
if (passwordPromptBackdrop) {
  passwordPromptBackdrop.addEventListener('click', () => {
    if (_activePasswordPrompt) _activePasswordPrompt(null);
  });
}

async function enableMultiUserWizard() {
  if (multiUserNoteEl) multiUserNoteEl.textContent = '';
  // Re-fetch authState so the bootstrap branch decision uses live data.
  await checkAuth();
  let password = '';
  if (!authState.adminHasPassword) {
    password = await showPasswordPrompt({
      title: '设置管理员密码',
      hint: '启用多用户前必须先设置管理员密码（至少 12 位）。请妥善保存：忘记后只能停服后手动改 users.json 重置。',
      label1: '新密码',
      label2: '确认新密码',
      requireConfirm: true,
      minLength: 12,
    });
    if (!password) return;
    try {
      await apiJson('/api/users', {
        method: 'POST',
        body: JSON.stringify({ action: 'set_admin_password', password }),
      });
      const data = await apiJson('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ user_id: 'default-user', password }),
      });
      setAuthToken(data.token);
    } catch (err) {
      if (multiUserNoteEl) multiUserNoteEl.textContent = `设置密码失败：${err.message}`;
      return;
    }
    // Refresh authState so a follow-up retry in the same session knows the
    // password is now set.
    await checkAuth();
  } else {
    password = await showPasswordPrompt({
      title: '确认启用多用户',
      hint: '请输入管理员密码确认。启用后所有用户必须重新登录。',
      label1: '管理员密码',
    });
    if (!password) return;
    // Verify the password BEFORE flipping the toggle so a wrong/forgotten
    // password cannot lock the admin out. /api/multi-user only checks the
    // admin token, not the password — without this gate the wizard would
    // happily enable multi-user with garbage input and the silent re-login
    // would then fail, stranding the user on the login screen.
    try {
      const data = await apiJson('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ user_id: 'default-user', password }),
      });
      // Adopt the freshly issued token so subsequent state-changing calls
      // stay authenticated even if some intermediate logic invalidated the
      // previous one.
      setAuthToken(data.token);
    } catch (err) {
      if (multiUserNoteEl) multiUserNoteEl.textContent = `密码错误：${err.message}`;
      return;
    }
  }
  try {
    await apiJson('/api/multi-user', {
      method: 'POST',
      body: JSON.stringify({ enabled: true, password }),
    });
  } catch (err) {
    if (multiUserNoteEl) multiUserNoteEl.textContent = `启用失败：${err.message}`;
    return;
  }
  // 后端清空所有 sessions 包含当前 admin token；用刚输入的密码静默重登。
  const ok = await silentReLogin(password);
  if (!ok) {
    clearAuthToken();
    showLoginScreen();
    return;
  }
  await runMainBoot();
}

async function disableMultiUserWizard() {
  if (multiUserNoteEl) multiUserNoteEl.textContent = '';
  const password = await showPasswordPrompt({
    title: '关闭多用户模式',
    hint: '关闭后所有其他用户立即注销，他们的 sessions 与 token 全部清空。请输入管理员密码确认。',
    label1: '管理员密码',
  });
  if (!password) return;
  // Verify password first; same reason as enable — /api/multi-user does not
  // re-check it, and a wrong password would strand the admin on the login
  // page after the toggle wipes sessions.
  try {
    const data = await apiJson('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ user_id: 'default-user', password }),
    });
    setAuthToken(data.token);
  } catch (err) {
    if (multiUserNoteEl) multiUserNoteEl.textContent = `密码错误：${err.message}`;
    return;
  }
  try {
    await apiJson('/api/multi-user', {
      method: 'POST',
      body: JSON.stringify({ enabled: false, password }),
    });
  } catch (err) {
    if (multiUserNoteEl) multiUserNoteEl.textContent = `关闭失败：${err.message}`;
    return;
  }
  // sessions 已被清空；single-user mode 下 admin 仍有密码 → silent re-login 仍走密码校验。
  const ok = await silentReLogin(password);
  if (!ok) {
    clearAuthToken();
    showLoginScreen();
    return;
  }
  await runMainBoot();
}

if (multiUserToggleBtnEl) {
  multiUserToggleBtnEl.addEventListener('click', async (event) => {
    event.preventDefault(); // Prevent default visual toggle; will update on success via renderMultiUserStatus
    if (authState.multiUserEnabled) {
      await disableMultiUserWizard();
    } else {
      await enableMultiUserWizard();
    }
  });
}

// ── User management (admin only) ────────────────────────────
const userListContainerEl = document.getElementById('userListContainer');
const createUserBtnEl = document.getElementById('createUserBtn');
const refreshUsersBtnEl = document.getElementById('refreshUsersBtn');
const userManagementNoteEl = document.getElementById('userManagementNote');

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]));
}

async function loadUsersList() {
  if (!userListContainerEl) return;
  if (!authState.multiUserEnabled || authState.role !== 'admin') {
    userListContainerEl.innerHTML = '';
    return;
  }
  try {
    const data = await apiJson('/api/users');
      const users = Array.isArray(data.users) ? data.users : [];
      const storage = data.storage || {};
      const orphanDirs = Array.isArray(storage.orphan_dirs) ? storage.orphan_dirs : [];
      const storageNote = [
        ...(orphanDirs.length ? [`孤儿目录：${orphanDirs.length}`] : []),
        ...(Array.isArray(storage.deleted_archives) && storage.deleted_archives.length ? [`已归档删除用户：${storage.deleted_archives.length}`] : []),
      ].join('；');
      const userRows = users.map(user => {
        const roleTag = user.role === 'admin' ? '<span class="user-role-tag admin">管理员</span>' : '<span class="user-role-tag">普通用户</span>';
        const statusTag = user.disabled ? '<span class="user-role-tag">已禁用</span>' : '';
        const userId = escapeHtml(user.user_id);
        const isAdminRow = user.user_id === 'default-user';
        const lifecycleAction = user.disabled
          ? `<button type="button" class="subtle-btn" data-user-action="enable" data-user-id="${userId}">启用</button>`
          : `<button type="button" class="subtle-btn" data-user-action="disable" data-user-id="${userId}">禁用</button>`;
        let actions = isAdminRow
          ? `<button type="button" class="subtle-btn" data-user-action="reset" data-user-id="${userId}">重置密码</button>`
          : `<button type="button" class="subtle-btn" data-user-action="reset" data-user-id="${userId}">重置密码</button>${lifecycleAction}<button type="button" class="subtle-danger" data-user-action="delete" data-user-id="${userId}">归档删除</button>`;
        
        if (user.user_id === authState.userId) {
          actions += `<button type="button" class="subtle-btn" data-user-action="change-password" data-user-id="${userId}">修改密码</button><button type="button" class="subtle-btn" data-user-action="logout" data-user-id="${userId}">登出</button>`;
        }
        return `
        <div class="user-list-row">
          <div class="user-meta">
            <span class="user-id">${userId}</span>
            ${roleTag}
            ${statusTag}
            
          </div>
          <div class="user-actions">${actions}</div>
        </div>
      `;
      }).join('');
      const orphanRows = orphanDirs.map(dir => {
        const dirId = escapeHtml(dir);
        return `
        <div class="user-list-row orphan-dir-row">
          <div class="user-meta">
            <span class="user-id">${dirId}</span>
            <span class="user-role-tag">孤儿目录</span>
          </div>
          <div class="user-actions"><button type="button" class="subtle-danger" data-user-action="archive-orphan" data-user-id="${dirId}">归档删除</button></div>
        </div>
      `;
      }).join('');
      // Preserve form before innerHTML
      const form = document.getElementById('changePasswordForm');
      if (form && form.parentElement === userListContainerEl) {
        document.body.appendChild(form); // move it temporarily
        form.hidden = true;
      }
      userListContainerEl.innerHTML = userRows + orphanRows;
      if (userManagementNoteEl) userManagementNoteEl.textContent = storageNote || '';
  } catch (err) {
    if (userManagementNoteEl) userManagementNoteEl.textContent = `加载失败：${err.message}`;
  }
}

if (userListContainerEl) {
  userListContainerEl.addEventListener('click', async (event) => {
    const target = event.target;
    if (!(target instanceof HTMLElement)) return;
    const action = target.getAttribute('data-user-action');
    const userId = target.getAttribute('data-user-id');
    if (!action || !userId) return;
    
    if (action === 'logout') {
      try {
        await apiPost('/api/logout');
      } catch (_err) {}
      window.location.reload();
      return;
    }
    
    if (action === 'change-password') {
      const form = document.getElementById('changePasswordForm');
      const row = target.closest('.user-list-row');
      if (form && row) {
        if (form.previousElementSibling === row && !form.hidden) {
          form.hidden = true;
        } else {
          row.insertAdjacentElement('afterend', form);
          form.hidden = false;
        }
      }
      return;
    }
    if (userManagementNoteEl) userManagementNoteEl.textContent = '';
    try {
      if (action === 'delete') {
        if (!window.confirm(`确认归档删除用户 "${userId}"？该用户会从账号列表移除，数据目录会移动到 _system/deleted-users。通常请优先使用“禁用”。`)) return;
        await apiJson('/api/users', {
          method: 'POST',
          body: JSON.stringify({ action: 'delete', user_id: userId }),
        });
      } else if (action === 'archive-orphan') {
        if (!window.confirm(`确认归档删除孤儿目录 "${userId}"？该目录会移动到 _system/deleted-users。`)) return;
        await apiJson('/api/users', {
          method: 'POST',
          body: JSON.stringify({ action: 'archive_orphan_dir', user_id: userId }),
        });
      } else if (action === 'disable') {
        if (!window.confirm(`确认禁用用户 "${userId}"？该用户将立即注销，但数据目录会保留。`)) return;
        await apiJson('/api/users', {
          method: 'POST',
          body: JSON.stringify({ action: 'disable', user_id: userId }),
        });
      } else if (action === 'enable') {
        await apiJson('/api/users', {
          method: 'POST',
          body: JSON.stringify({ action: 'enable', user_id: userId }),
        });
      } else if (action === 'reset') {
        const password = await showPasswordPrompt({
          title: `重置 ${userId} 的密码`,
          hint: '请输入至少 12 位的新密码。',
          label1: '新密码',
          label2: '确认新密码',
          requireConfirm: true,
          minLength: 12,
        });
        if (!password) return;
        if (password.length < 12) {
          if (userManagementNoteEl) userManagementNoteEl.textContent = '密码至少需要 12 位';
          return;
        }
        if (userId === 'default-user') {
          await apiJson('/api/users', {
            method: 'POST',
            body: JSON.stringify({ action: 'set_admin_password', password }),
          });
          if (!await silentReLogin(password)) {
            throw new Error('管理员密码已更新，但自动重新登录失败，请手动登录');
          }
        } else {
          await apiJson('/api/users', {
            method: 'POST',
            body: JSON.stringify({ action: 'reset_password', user_id: userId, password }),
          });
        }
      }
      await loadUsersList();
    } catch (err) {
      if (userManagementNoteEl) userManagementNoteEl.textContent = err.message;
    }
  });
}

if (createUserBtnEl) {
  createUserBtnEl.addEventListener('click', async () => {
    const userId = window.prompt('新用户名（字母/数字/下划线/短横线，1-64 位）');
    if (!userId) return;
    const password = await showPasswordPrompt({
      title: `为 ${userId} 设置初始密码`,
      hint: '请输入至少 12 位的初始密码。',
      label1: '初始密码',
      label2: '确认密码',
      requireConfirm: true,
      minLength: 12,
    });
    if (!password) return;
    if (password.length < 12) {
      if (userManagementNoteEl) userManagementNoteEl.textContent = '密码至少需要 12 位';
      return;
    }
    if (userManagementNoteEl) userManagementNoteEl.textContent = '';
    try {
      await apiJson('/api/users', {
        method: 'POST',
        body: JSON.stringify({ action: 'create', user_id: userId, password }),
      });
      await loadUsersList();
    } catch (err) {
      if (userManagementNoteEl) userManagementNoteEl.textContent = err.message;
    }
  });
}

if (refreshUsersBtnEl) {
  refreshUsersBtnEl.addEventListener('click', () => loadUsersList());
}

// 切到"账号"tab 时刷新多用户状态与用户列表（仅 admin 看得到这两个 section）
document.addEventListener('click', (event) => {
  const target = event.target;
  if (!(target instanceof HTMLElement)) return;
  if (!target.matches('.settings-tab-btn')) return;
  const tab = target.getAttribute('data-tab');
  if (tab === 'account') {
    renderMultiUserStatus();
    if (authState.role === 'admin' && authState.multiUserEnabled) {
      loadUsersList();
    }
  }
});

// Character Carousel Controls
const charCarouselPrev = document.getElementById('charCarouselPrev');
const charCarouselNext = document.getElementById('charCarouselNext');

if (charCarouselPrev && characterManageGrid) {
  charCarouselPrev.addEventListener('click', () => {
    characterManageGrid.scrollBy({ left: -300, behavior: 'smooth' });
  });
}
if (charCarouselNext && characterManageGrid) {
  charCarouselNext.addEventListener('click', () => {
    characterManageGrid.scrollBy({ left: 300, behavior: 'smooth' });
  });
}

(async function init() {
  setStatus('初始化中...', 'working');
  try {
    await checkAuth();
    // multi-user enabled but unauthenticated → defer the rest of the boot to
    // the login flow; runMainBoot() picks up after a successful login.
    if (authState.multiUserEnabled && !authState.userId) {
      showLoginScreen();
      return;
    }
    await runMainBoot();
  } catch (err) {
    console.error('init failed', err);
    setStatus('初始化失败', 'error');
  }
})();
