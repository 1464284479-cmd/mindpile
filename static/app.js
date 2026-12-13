(() => {
  "use strict";

  const STORAGE_KEY = "cognitiveStudio.v2";
  const VOICE_SILENCE_MS = 5000;
  const ENDING_RE =
    /(回答完毕|回答结束|作答完毕|这就是我的回答|我说完了|answer complete|i'm done|done speaking)[\s,.!?，。！？]*$/i;
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const uid = () =>
    globalThis.crypto?.randomUUID?.() ||
    `id_${Date.now()}_${Math.random().toString(36).slice(2)}`;
  const nowIso = () => new Date().toISOString();
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  const defaultState = {
    lang: "zh",
    lastView: "today",
    profile: {
      display_name: "",
      profession: "",
      industry: "",
      career_stage: "",
      focus_goal: "",
      avatar_data: "",
      preferences: {},
    },
    events: [],
    eventOwner: "guest",
    eventOwnerKnown: true,
    eventCache: { guest: [] },
    plans: [],
  };

  function loadState() {
    try {
      const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
      if (!stored || typeof stored !== "object") return structuredClone(defaultState);
      return {
        ...structuredClone(defaultState),
        ...stored,
        profile: { ...defaultState.profile, ...(stored.profile || {}) },
        events: Array.isArray(stored.events) ? stored.events : [],
        eventOwner: String(stored.eventOwner || "guest"),
        eventOwnerKnown: Object.prototype.hasOwnProperty.call(stored, "eventOwner"),
        eventCache: {
          guest: [],
          ...(stored.eventCache && typeof stored.eventCache === "object" ? stored.eventCache : {}),
        },
        plans: Array.isArray(stored.plans) ? stored.plans : [],
      };
    } catch {
      return structuredClone(defaultState);
    }
  }

  const state = loadState();
  let currentUser = null;
  let personalMemory = null;
  let personalizationTimer = null;
  let proactiveInsights = [];
  let proactiveRefreshTimer = null;
  let proactiveRefreshInFlight = false;
  let assistantMessages = [];
  let assistantStatus = null;
  let assistantMemoryRecords = [];
  let assistantSavedTokens = 0;
  let assistantBusy = false;
  let assistantThreads = [];
  let assistantCurrentThread = null;
  let assistantSearchTimer = null;
  let assistantLocateMessageId = "";
  let memoryLibraryItems = [];
  let memoryLibraryChanges = [];
  let memoryCategoryData = {};
  let memoryLibraryCategory = "";
  let memoryLibraryStatus = "active";
  let memoryLibraryQuery = "";
  let memoryLibraryDateRange = "30d";
  let memoryLibraryView = "list";
  let selectedMemoryId = "";
  const collapsedMemoryDates = new Set();
  let petJustDragged = false;
  let captchaChallenge = null;
  let pendingAuthView = "";
  let pendingAvatarData = "";
  const assetExpanded = new Set();
  let activeView = "today";
  let platformMeta = null;
  let techCatalog = null;
  let authMode = "login";
  let practiceMode = "focus";
  let practiceTrack = "interview";
  let practice = null;
  let practiceRecommendations = [];
  let selectedPracticeRecommendation = null;
  let practiceTimer = null;
  let practiceParticleFrame = 0;
  let practiceParticlePaused = false;
  let practiceParticleCanvas = null;
  let practiceParticleContext = null;
  let practiceStartedAt = 0;
  let practiceRecognition = null;
  let practiceListening = false;
  let practiceFinishingVoice = false;
  let practiceVoiceBase = "";
  let practiceSilenceTimer = null;
  let practiceAudioRecorder = null;
  let practiceAudioStream = null;
  let practiceAudioChunks = [];
  let practiceAudioBlob = null;
  let practiceAudioUrl = "";
  let practiceAudioElement = null;
  let practiceAudioPeaks = [];
  let practiceAudioFrame = 0;
  let practiceAudioResizeObserver = null;
  let practiceRecordingRequested = false;
  let practiceRecordingError = "";
  let evidenceCase = null;
  let evidenceSelected = "";
  let evidenceFocus = 3;
  let evidenceDone = false;
  let evidenceRun = null;
  let dataset = null;
  let preferredDataChart = "";
  let currentAnalysis = null;
  let currentDataProfile = null;
  let currentAnomalies = [];
  let currentIssues = [];
  let dataAnalysisHistory = [];
  let dataAnalysisSelection = [];
  let dataIssueFilter = "all";
  let selectedDataIssue = null;
  let dataAnomalyReviews = new Map();
  let dataSourceMode = "paste";
  let charts = {};
  let planFilter = "active";
  let planCreateMode = "system";
  let desktopNoteWindow = null;
  let desktopNotePlanId = "";
  let landingCardIndex = 1;
  let landingCardTimer = null;
  let landingCarouselPaused = false;
  let landingCarouselHovered = false;
  let todayCarouselIndex = 0;
  let todayCarouselItems = [];
  let todayCarouselTimer = null;
  let todayCarouselPaused = false;
  let todayCarouselHovered = false;
  let researchProject = null;
  let selectedResearchSource = "";
  let selectedResearchGap = "";
  let selectedCapability = "structure";

  function lang() {
    return state.lang === "en" ? "en" : "zh";
  }

  function bi(zh, en) {
    return lang() === "en" ? en : zh;
  }

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[char]));
  }

  function saveState() {
    state.events = state.events.slice(0, 800);
    state.plans = state.plans.slice(0, 100);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    if (currentUser) scheduleProactiveRefresh();
  }

  async function api(path, options = {}) {
    const request = {
      credentials: "same-origin",
      ...options,
      headers: { ...(options.headers || {}) },
    };
    if (options.body && typeof options.body !== "string") {
      request.headers["Content-Type"] = "application/json";
      request.body = JSON.stringify(options.body);
    }
    const response = await fetch(path, request);
    const kind = response.headers.get("content-type") || "";
    if (!response.ok) {
      const text = kind.includes("json") ? JSON.stringify(await response.json()) : await response.text();
      throw new Error(text || `Request failed: ${response.status}`);
    }
    return kind.includes("json") ? response.json() : response;
  }

  function setBusy(button, busy) {
    if (!button) return;
    button.disabled = busy;
    button.classList.toggle("is-loading", busy);
  }

  function toast(message, type = "") {
    const node = document.createElement("div");
    node.className = `toast ${type ? `is-${type}` : ""}`;
    node.textContent = message;
    $("#toastStack").appendChild(node);
    setTimeout(() => {
      node.style.opacity = "0";
    }, 2800);
    setTimeout(() => node.remove(), 3200);
  }

  function setStatus(message, mode = "") {
    $("#ambientStatusText").textContent = message;
    $("#ambientStatus").className = `ambient-status ${mode ? `is-${mode}` : ""}`;
  }

  function resetStatusLater() {
    setTimeout(() => {
      if ($("#ambientStatus").classList.contains("is-working")) return;
      setStatus(bi("准备就绪", "Ready"));
    }, 2400);
  }

  function profileData() {
    return currentUser
      ? {
          display_name: currentUser.display_name || currentUser.username || "",
          profession: currentUser.profession || "",
          industry: currentUser.industry || "",
          career_stage: currentUser.career_stage || "",
          focus_goal: currentUser.focus_goal || "",
          avatar_data: currentUser.avatar_data || "",
          preferences: currentUser.preferences || {},
        }
      : state.profile;
  }

  function displayName() {
    const profile = profileData();
    return profile.display_name || currentUser?.username || bi("游客", "Guest");
  }

  function formatDate(value, time = false) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return new Intl.DateTimeFormat(lang() === "en" ? "en-US" : "zh-CN", {
      month: "short",
      day: "numeric",
      ...(time ? { hour: "2-digit", minute: "2-digit" } : {}),
    }).format(date);
  }

  function dateInputValue(date) {
    return date.toISOString().slice(0, 10);
  }

  function updatePreferenceLabels() {
    const options = {
      "#profilePracticePreference": {
        "": bi("自动匹配", "Auto match"),
        interview: bi("技术面试", "Technical interview"),
        defense: bi("学术答辩", "Academic defence"),
        workplace: bi("职场沟通", "Workplace communication"),
        relationship: bi("关系沟通", "Relationship communication"),
      },
      "#profileResearchPreference": {
        mechanism: bi("机制解释", "Mechanism"),
        evidence: bi("证据一致性", "Evidence"),
        method: bi("方法比较", "Method"),
        application: bi("应用转化", "Application"),
      },
      "#profileDataPreference": {
        compare: bi("分组对比", "Comparison"),
        trend: bi("趋势变化", "Trend"),
        anomaly: bi("异常定位", "Anomaly"),
        causal: bi("关系验证", "Relationship"),
      },
      "#profileMemoryPreference": {
        balanced: bi("均衡巩固", "Balanced"),
        challenge: bi("高压挑战", "Challenge"),
        spaced: bi("间隔复习", "Spaced review"),
      },
    };
    Object.entries(options).forEach(([selector, labels]) => {
      $$(`${selector} option`).forEach((option) => {
        option.textContent = labels[option.value] || option.textContent;
      });
    });
  }

  function localizeStatic() {
    document.documentElement.lang = lang() === "en" ? "en" : "zh-CN";
    $$("[data-zh][data-en]").forEach((element) => {
      const value = element.dataset[lang()];
      if (value) element.textContent = value;
    });
    $("#languageButton").textContent = lang() === "en" ? "中" : "EN";
    $("#practiceAnswer").placeholder = bi(
      "先说结论，再说明依据、行动和验证方式。",
      "Start with the conclusion, then evidence, action, and verification."
    );
    $("#dataQuestion").placeholder = "";
    $("#dataPasteInput").placeholder = bi(
      "粘贴 Excel、网页或聊天记录中的表格内容……",
      "Paste a table from Excel, a web page, or a chat..."
    );
    $("#assetSearch").placeholder = bi("搜索成果、场景或标题", "Search outputs, scenarios, or titles");
    const typeLabels = lang() === "en"
      ? { bar: "Bar", line: "Line", doughnut: "Doughnut", heatmap: "Heatmap", scatter: "Scatter", box: "Box plot" }
      : { bar: "柱状图", line: "折线图", doughnut: "环形图", heatmap: "热力图", scatter: "散点图", box: "箱线图" };
    $$("#chartType option").forEach((option) => {
      option.textContent = typeLabels[option.value] || option.textContent;
    });
    const aggLabels = lang() === "en"
      ? { sum: "Sum", avg: "Average" }
      : { sum: "求和", avg: "平均值" };
    $$("#chartAgg option").forEach((option) => {
      option.textContent = aggLabels[option.value] || option.textContent;
    });
    updateAccount();
    updateProfileDisplay();
    updateEvidenceProfileNote();
    updatePreferenceLabels();
    $("#landingLanguageButton").textContent = lang() === "en" ? "中" : "EN";
  }

  function hydrateLandingDepth() {
    const depth = $("#landingDepthText");
    const face = depth?.querySelector(".landing__depth-face");
    if (!depth || !face || depth.dataset.ready === "true") return;
    const text = depth.dataset.text || face.textContent || "MindPile";
    for (let index = 18; index >= 1; index -= 1) {
      const layer = document.createElement("span");
      layer.className = "landing__depth-layer";
      layer.style.setProperty("--i", index);
      layer.setAttribute("aria-hidden", "true");
      layer.textContent = text;
      depth.insertBefore(layer, face);
    }
    depth.dataset.ready = "true";
  }

  function updateLandingCarouselPauseButton() {
    const button = $("#landingCarouselPause");
    if (!button) return;
    button.setAttribute("aria-pressed", landingCarouselPaused ? "true" : "false");
    button.setAttribute(
      "aria-label",
      landingCarouselPaused ? bi("继续预览轮播", "Resume preview carousel") : bi("暂停预览轮播", "Pause preview carousel")
    );
    button.innerHTML = `<svg aria-hidden="true"><use href="#icon-${landingCarouselPaused ? "play" : "pause"}"></use></svg>`;
  }

  function renderLandingCards() {
    const cards = $$("[data-landing-card]");
    cards.forEach((card, index) => {
      const relative = (index - landingCardIndex + cards.length) % cards.length;
      const position = relative === 0 ? "center" : relative === 1 ? "right" : "left";
      card.dataset.position = position;
      card.setAttribute("aria-pressed", position === "center" ? "true" : "false");
    });
    $$("[data-landing-dot]").forEach((dot) => {
      const active = Number(dot.dataset.landingDot) === landingCardIndex;
      dot.classList.toggle("is-active", active);
      dot.setAttribute("aria-current", active ? "true" : "false");
    });
    updateLandingCarouselPauseButton();
  }

  function stopLandingCarousel() {
    if (landingCardTimer) {
      clearInterval(landingCardTimer);
      landingCardTimer = null;
    }
  }

  function startLandingCarousel() {
    stopLandingCarousel();
    if (
      landingCarouselPaused ||
      landingCarouselHovered ||
      document.hidden ||
      !document.body.classList.contains("landing-active") ||
      matchMedia("(prefers-reduced-motion: reduce)").matches
    ) {
      return;
    }
    landingCardTimer = setInterval(() => {
      if (!document.body.classList.contains("landing-active") || landingCarouselHovered) return;
      landingCardIndex = (landingCardIndex + 1) % 3;
      renderLandingCards();
    }, 6200);
  }

  function moveLandingCardTo(index, enterWhenActive = false) {
    const cards = $$("[data-landing-card]");
    if (!cards.length) return;
    const normalized = (Number(index) + cards.length) % cards.length;
    if (enterWhenActive && normalized === landingCardIndex) {
      enterWorkspace(cards[normalized].dataset.landingCard);
      return;
    }
    landingCardIndex = normalized;
    renderLandingCards();
    startLandingCarousel();
  }

  function bindLandingNav() {
    const nav = $("#landingNavLinks");
    const indicator = nav?.querySelector(".landing__nav-indicator");
    const buttons = nav ? $$("button", nav) : [];
    if (!nav || !indicator || !buttons.length) return;
    const move = (button) => {
      indicator.style.width = `${button.offsetWidth}px`;
      indicator.style.transform = `translateX(${button.offsetLeft - 4}px)`;
      indicator.classList.add("is-visible");
    };
    buttons.forEach((button) => {
      button.addEventListener("pointerenter", () => move(button));
      button.addEventListener("focus", () => move(button));
    });
    nav.addEventListener("pointerleave", () => {
      if (!nav.contains(document.activeElement)) indicator.classList.remove("is-visible");
    });
    nav.addEventListener("focusout", (event) => {
      if (!nav.contains(event.relatedTarget)) indicator.classList.remove("is-visible");
    });
  }

  function bindLandingCarousel() {
    const cards = $$("[data-landing-card]");
    if (!cards.length) return;
    renderLandingCards();
    cards.forEach((card, index) => {
      const activate = () => moveLandingCardTo(index, true);
      card.addEventListener("click", activate);
      card.addEventListener("keydown", (event) => {
        if (!["Enter", " "].includes(event.key)) return;
        event.preventDefault();
        activate();
      });
    });
    $$("[data-landing-dot]").forEach((dot) => {
      dot.addEventListener("click", () => moveLandingCardTo(Number(dot.dataset.landingDot)));
    });
    $("#landingCarouselPause")?.addEventListener("click", () => {
      landingCarouselPaused = !landingCarouselPaused;
      if (landingCarouselPaused) stopLandingCarousel();
      else startLandingCarousel();
      updateLandingCarouselPauseButton();
    });
    const showcase = $("#landingShowcase");
    showcase?.addEventListener("pointerenter", () => {
      landingCarouselHovered = true;
      stopLandingCarousel();
    });
    showcase?.addEventListener("pointerleave", () => {
      landingCarouselHovered = false;
      startLandingCarousel();
    });
    showcase?.addEventListener("focusin", () => {
      landingCarouselHovered = true;
      stopLandingCarousel();
    });
    showcase?.addEventListener("focusout", (event) => {
      if (showcase.contains(event.relatedTarget)) return;
      landingCarouselHovered = false;
      startLandingCarousel();
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) stopLandingCarousel();
      else startLandingCarousel();
    });
    startLandingCarousel();
  }

  function enterWorkspace(target = "today") {
    const landing = $("#landing");
    const nextView = ["today", "memory", "practice", "data", "plan", "research", "assets"].includes(target)
      ? target
      : "today";
    if (!landing || landing.classList.contains("is-leaving")) {
      setView(nextView);
      return;
    }
    stopLandingCarousel();
    landing.classList.add("is-leaving");
    setTimeout(() => document.body.classList.remove("landing-active"), 90);
    setTimeout(() => {
      landing.hidden = true;
      setView(nextView);
    }, 620);
  }

  function bindLanding() {
    $$("[data-landing-view]").forEach((button) => {
      button.addEventListener("click", () => {
        if (button.dataset.landingView === "assets" && !currentUser) {
          pendingAuthView = "assets";
          openAuth("login");
          return;
        }
        enterWorkspace(button.dataset.landingView);
      });
    });
    $("#landingLanguageButton")?.addEventListener("click", () =>
      setLanguage(lang() === "zh" ? "en" : "zh")
    );
    bindLandingNav();
    bindLandingCarousel();
  }

  function setLanguage(next) {
    state.lang = next === "en" ? "en" : "zh";
    saveState();
    localizeStatic();
    renderTracks();
    renderToday();
    renderPlan();
    renderResearchAssistant();
    renderAssets();
    renderAssistantLogs();
    renderAssistantThreads();
    renderAssistantMemoryPanel();
    $("#petAssistantInput").placeholder = bi(
      "问记忆、偏好、下一步，或让我打开一个模块。",
      "Ask about memory, preferences, next steps, or a workspace."
    );
    $("#piloThreadSearchInput").placeholder = bi("搜索对话或消息", "Search conversations or messages");
    resetPractice();
    closeEvidence();
    if (currentUser) {
      loadPersonalization();
      scheduleProactiveRefresh(260);
    } else {
      proactiveInsights = localProactiveInsights();
      renderProactiveInsights();
    }
    setStatus(bi("语言已切换", "Language updated"));
    resetStatusLater();
  }

  function personalId() {
    return currentUser?.personal_id || `MP-${currentUser?.id ? String(currentUser.id).padStart(4, "0") : "GUEST"}`;
  }

  function setEventOwner(owner, events = null) {
    const previous = String(state.eventOwner || "guest");
    state.eventCache[previous] = state.events.slice(0, 800);
    const next = String(owner || "guest");
    state.eventOwner = next;
    state.eventOwnerKnown = true;
    state.eventCache[next] = Array.isArray(events)
      ? events.slice(0, 800)
      : (state.eventCache[next] || []);
    state.events = state.eventCache[next].slice();
    saveState();
  }

  function paintAvatar(element, name, avatarData = "") {
    if (!element) return;
    const initial = (name[0] || "G").toUpperCase();
    element.textContent = avatarData ? "" : initial;
    element.style.backgroundImage = avatarData ? `url("${avatarData}")` : "";
    element.classList.toggle("has-image", Boolean(avatarData));
  }

  function updateAccount() {
    const name = displayName();
    $("#accountLabel").textContent = name;
    paintAvatar($("#accountAvatar"), name, profileData().avatar_data);
    $("#accountMenuId").textContent = personalId();
    $("#accountMenuName").textContent = `${name}${currentUser ? ` · ${currentUser.username}` : ""}`;
    $("[data-account-profile]").hidden = !currentUser;
    $("[data-account-logout]").hidden = !currentUser;
  }

  function toggleAccountMenu(force) {
    const menu = $("#accountMenu");
    const button = $("#accountButton");
    const show = typeof force === "boolean" ? force : menu.hidden;
    menu.hidden = !show;
    button.setAttribute("aria-expanded", show ? "true" : "false");
  }

  function setView(view, updateHash = true) {
    if (!["today", "memory", "practice", "data", "plan", "research", "assets"].includes(view)) return;
    if (practiceListening) stopPracticeVoice(true);
    stopTodayCarousel();
    activeView = view;
    state.lastView = view;
    saveState();
    $$(".view").forEach((section) => {
      const active = section.dataset.view === view;
      section.hidden = !active;
      section.classList.toggle("is-active", active);
    });
    $$(".main-nav__item").forEach((button) => {
      const active = button.dataset.viewTarget === (view === "assets" ? "today" : view);
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
    });
    if (updateHash) history.replaceState(null, "", `#${view}`);
    window.scrollTo({ top: 0, behavior: "smooth" });
    if (view === "today") renderToday();
    if (view === "memory") loadMemoryLibrary();
    if (view === "data") loadDataAnalysisHistory();
    if (view === "plan") renderPlan();
    if (view === "research") renderResearchAssistant();
    if (view === "assets") renderAssets();
    if (view === "practice") startPracticeParticles();
    else stopPracticeParticles();
    if (view === "practice") {
      requestAnimationFrame(() => {
        const button = $("#memoryPetButton");
        if (!button) return;
        applyPetPosition(window.innerWidth - button.offsetWidth - 18, window.innerHeight - button.offsetHeight - 24);
      });
    }
    applyProactiveCues();
    setStatus(
      view === "today"
        ? bi("已加载今日行动", "Today's actions loaded")
        : view === "memory"
          ? bi("记忆库已载入", "Memory loaded")
        : view === "practice"
          ? bi("选择场景开始练习", "Choose a practice space")
          : view === "data"
            ? bi("等待导入数据", "Ready for data")
            : view === "plan"
              ? bi("计划只使用已确认日期", "Using confirmed dates only")
              : view === "research"
                ? bi("研究项目已就绪", "Research workspace ready")
                : bi("成果已载入", "Assets loaded")
    );
    resetStatusLater();
  }

  function bindNavigation() {
    $$("[data-view-target]").forEach((button) => {
      button.addEventListener("click", () => setView(button.dataset.viewTarget));
    });
    $$(".main-nav__item").forEach((button) => {
      button.addEventListener("keydown", (event) => {
        if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
        event.preventDefault();
        const items = $$(".main-nav__item");
        const index = items.indexOf(button);
        const next = items[(index + (event.key === "ArrowRight" ? 1 : -1) + items.length) % items.length];
        next.focus();
        next.click();
      });
    });
  }

  function addEvent(module, type, payload, title, summary) {
    const event = {
      id: uid(),
      module,
      type,
      payload: payload || {},
      title: title || type,
      summary: summary || "",
      createdAt: nowIso(),
    };
    state.events.unshift(event);
    state.eventCache[String(state.eventOwner || "guest")] = state.events.slice(0, 800);
    saveState();
    if (currentUser) {
      api("/api/events", { method: "POST", body: { events: [event] } })
        .catch(() => {})
        .finally(() => scheduleProactiveRefresh(900));
      schedulePersonalizationRefresh();
    } else {
      scheduleProactiveRefresh(500);
    }
    setStatus(bi("已自动保存到成果库", "Saved to assets"), "saved");
    return event;
  }

  function moduleIconName(module) {
    return {
      practice: "practice",
      data: "chart",
      plan: "plan",
      research: "book",
      evidence: "shield",
      assets: "assets",
    }[module] || "assets";
  }

  function viewForModule(module) {
    return ["practice", "data", "plan", "research"].includes(module) ? module : "assets";
  }

  function todayKey(value = new Date()) {
    return new Date(value).toISOString().slice(0, 10);
  }

  const CAPABILITY_DEFINITIONS = [
    { id: "structure", zh: "结构表达", en: "Structure", module: "practice", icon: "code" },
    { id: "pressure", zh: "压力稳定", en: "Pressure", module: "practice", icon: "shield" },
    { id: "accuracy", zh: "证据准确", en: "Accuracy", module: "practice", icon: "check" },
    { id: "adaptability", zh: "灵活应变", en: "Adaptability", module: "practice", icon: "spark" },
    { id: "data", zh: "数据判断", en: "Data", module: "data", icon: "chart" },
    { id: "execution", zh: "推进执行", en: "Execution", module: "plan", icon: "plan" },
  ];

  function capabilityStats(values, evidence) {
    const numbers = values.map(Number).filter(Number.isFinite);
    if (!numbers.length) {
      return { score: null, evidence: 0, lower: null, upper: null, confidence: 0, staleDays: null, items: evidence };
    }
    const mean = numbers.reduce((sum, value) => sum + value, 0) / numbers.length;
    const variance = numbers.length > 1
      ? numbers.reduce((sum, value) => sum + (value - mean) ** 2, 0) / (numbers.length - 1)
      : 0;
    const margin = numbers.length > 1
      ? Math.max(3, 1.96 * Math.sqrt(variance) / Math.sqrt(numbers.length))
      : 22;
    return {
      score: Math.round(mean),
      evidence: evidence.length,
      lower: Math.max(0, Math.round(mean - margin)),
      upper: Math.min(100, Math.round(mean + margin)),
      confidence: Math.max(25, Math.min(96, Math.round(100 - margin))),
      staleDays: evidence
        .map((item) => new Date(item.date || 0).getTime())
        .filter(Number.isFinite)
        .reduce((latest, time) => Math.max(latest, time), 0) > 0
          ? Math.max(0, Math.floor((Date.now() - evidence
              .map((item) => new Date(item.date || 0).getTime())
              .filter(Number.isFinite)
              .reduce((latest, time) => Math.max(latest, time), 0)) / 86400000))
          : null,
      items: evidence,
    };
  }

  function capabilityData() {
    const practiceEvents = state.events.filter(
      (event) => event.module === "practice" && event.type === "practice_round"
    );
    const dataEvents = state.events.filter(
      (event) => event.module === "data" &&
        event.type === "data_analysis" &&
        Number.isFinite(Number(event.payload?.quality_score))
    );
    const taskEvidence = state.plans.flatMap((plan) =>
      (plan.tasks || []).map((task) => ({
        title: `${plan.title} · ${task.title}`,
        value: task.done ? 100 : 0,
        module: "plan",
        date: task.completedAt || plan.createdAt || plan.due,
      }))
    );
    const practiceSignal = (key) =>
      practiceEvents
        .map((event) => ({
          title: event.title,
          value: Number(event.payload?.dimensions?.[key]),
          module: "practice",
          date: event.createdAt,
        }))
        .filter((item) => Number.isFinite(item.value));
    const structureValues = practiceEvents
      .map((event) => {
        const logic = Number(event.payload?.dimensions?.logic);
        const mainline = Number(event.payload?.dimensions?.mainline);
        const values = [logic, mainline].filter(Number.isFinite);
        return {
          title: event.title,
          value: values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : NaN,
          module: "practice",
          date: event.createdAt,
        };
      })
      .filter((item) => Number.isFinite(item.value));
    const dataEvidence = dataEvents.map((event) => ({
      title: event.title,
      value: Number(event.payload.quality_score),
      module: "data",
      date: event.createdAt,
    }));
    return {
      structure: capabilityStats(structureValues.map((item) => item.value), structureValues),
      pressure: capabilityStats(practiceSignal("pressure").map((item) => item.value), practiceSignal("pressure")),
      accuracy: capabilityStats(practiceSignal("accuracy").map((item) => item.value), practiceSignal("accuracy")),
      adaptability: capabilityStats(practiceSignal("adaptability").map((item) => item.value), practiceSignal("adaptability")),
      data: capabilityStats(dataEvidence.map((item) => item.value), dataEvidence),
      execution: capabilityStats(taskEvidence.map((item) => item.value), taskEvidence),
    };
  }

  function renderCapabilityDetail(id, data) {
    const definition = CAPABILITY_DEFINITIONS.find((item) => item.id === id) || CAPABILITY_DEFINITIONS[0];
    const stats = data[definition.id];
    const latestEvidence = stats.items[stats.items.length - 1]?.title || "";
    const detail = $("#capabilityDetail");
    if (!detail) return;
    selectedCapability = definition.id;
    $$("[data-capability-id]").forEach((node) =>
      node.classList.toggle("is-active", node.dataset.capabilityId === definition.id)
    );
    detail.innerHTML = `
      <div>
        <strong>${definition[lang()]}</strong>
        <span title="${esc(latestEvidence)}">${stats.evidence
          ? `${bi("证据", "Evidence")} ${stats.evidence} · 95% CI ${stats.lower}–${stats.upper}${stats.staleDays > 21 ? ` · ${bi("需复测", "Retest")}` : ""} · ${esc(latestEvidence)}`
          : bi("等待真实训练记录", "Waiting for evidence")}</span>
      </div>
      <div class="capability-detail-actions">
        <button type="button" data-capability-export aria-label="${bi("导出能力证据", "Export capability evidence")}">
          <svg aria-hidden="true"><use href="#icon-download"></use></svg>
        </button>
        <button type="button" data-capability-go="${definition.module}" aria-label="${bi(`前往${definition[lang()]}训练`, `Open ${definition[lang()]} practice`)}">
          <svg aria-hidden="true"><use href="#icon-arrow"></use></svg>
        </button>
      </div>`;
    detail.querySelector("[data-capability-go]")?.addEventListener("click", () => setView(definition.module));
    detail.querySelector("[data-capability-export]")?.addEventListener("click", () => {
      const all = capabilityData();
      const lines = [bi("# 能力证据报告", "# Capability evidence report"), ""];
      CAPABILITY_DEFINITIONS.forEach((item) => {
        const value = all[item.id];
        lines.push(
          `## ${item[lang()]}`,
          value.evidence
            ? `- ${bi("证据数", "Evidence")}: ${value.evidence}\n- ${bi("估计值", "Estimate")}: ${value.score}\n- 95% CI: ${value.lower}–${value.upper}`
            : `- ${bi("暂无证据", "No evidence")}`,
          ""
        );
      });
      const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "capability_evidence.md";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 2000);
    });
  }

  function renderCapabilityGraph() {
    const map = $("#capabilityMap");
    if (!map) return;
    const data = capabilityData();
    const available = Object.values(data).filter((item) => item.score !== null);
    const overall = available.length
      ? Math.round(available.reduce((sum, item) => sum + item.score, 0) / available.length)
      : null;
    const totalEvidence = new Set(
      Object.values(data).flatMap((item) => item.items.map((evidence) => `${evidence.module}:${evidence.title}`))
    ).size;
    const count = $("#capabilityEvidenceCount");
    if (count) count.textContent = totalEvidence
      ? `${totalEvidence} ${bi("证据", "evidence")}`
      : bi("待测量", "Not measured");
    const positions = {
      structure: { side: "left", top: 7 },
      pressure: { side: "left", top: 40 },
      adaptability: { side: "left", top: 73 },
      accuracy: { side: "right", top: 7 },
      data: { side: "right", top: 40 },
      execution: { side: "right", top: 73 },
    };
    const lines = CAPABILITY_DEFINITIONS.map((definition) => {
      const point = positions[definition.id];
      const y = 18 + point.top * 2.18;
      return point.side === "left"
        ? `<path d="M210 128 C168 128 145 ${y} 112 ${y}"/>`
        : `<path d="M250 128 C292 128 315 ${y} 348 ${y}"/>`;
    }).join("");
    map.innerHTML = `
      <svg viewBox="0 0 460 250" preserveAspectRatio="none" aria-hidden="true">
        <g>${lines}</g>
      </svg>
      <div class="capability-core">
        <strong>${overall ?? "—"}</strong>
        <span>${bi("综合", "Overall")}</span>
      </div>
      ${CAPABILITY_DEFINITIONS.map((definition) => {
        const stats = data[definition.id];
        const position = positions[definition.id];
        return `<button class="capability-node ${stats.score === null ? "is-empty" : ""} ${selectedCapability === definition.id ? "is-active" : ""}" type="button" data-capability-id="${definition.id}" data-side="${position.side}" style="--cap-top:${position.top}%" aria-pressed="${selectedCapability === definition.id ? "true" : "false"}">
          <span><svg aria-hidden="true"><use href="#icon-${definition.icon}"></use></svg>${definition[lang()]}</span>
          <b>${stats.score ?? "—"}</b>
          <i style="--cap-value:${stats.score ?? 0}%"></i>
        </button>`;
      }).join("")}`;
    $$("[data-capability-id]", map).forEach((button) => {
      button.addEventListener("click", () => {
        selectedCapability = button.dataset.capabilityId;
        renderCapabilityGraph();
      });
    });
    renderCapabilityDetail(selectedCapability, data);
  }

  function pendingTask() {
    const tasks = state.plans
      .flatMap((plan) =>
        (plan.tasks || []).map((task) => ({ ...task, planTitle: plan.title, priority: Boolean(plan.priority) }))
      )
      .filter((task) => !task.done)
      .sort((a, b) => {
        if (a.priority !== b.priority) return a.priority ? -1 : 1;
        return new Date(a.due) - new Date(b.due);
      });
    return tasks[0] || null;
  }

  function todayNoteOffset(index, activeIndex, total) {
    if (total <= 1) return 0;
    let offset = (index - activeIndex + total) % total;
    if (offset > total / 2) offset -= total;
    return Math.max(-2, Math.min(2, offset));
  }

  function buildTodayCarouselItems(task) {
    const plans = state.plans
      .filter((plan) => !plan.archived)
      .sort((a, b) => {
        if (Boolean(a.priority) !== Boolean(b.priority)) return a.priority ? -1 : 1;
        return new Date(a.due || 0) - new Date(b.due || 0);
      })
      .slice(0, 5);

    if (plans.length) {
      return plans.map((plan, index) => {
        const done = (plan.tasks || []).filter((item) => item.done).length;
        const total = Math.max((plan.tasks || []).length, 1);
        return {
          id: plan.id,
          title: plan.title,
          eyebrow: plan.output || bi("当前推进任务", "Active plan"),
          status: planComplete(plan) ? bi("待归档", "Ready") : bi("进行中", "Active"),
          due: plan.due || bi("未设置日期", "No date"),
          done,
          total,
          tone: ["blue", "mint", "fog", "paper"][index % 4],
          icon: "plan",
        };
      });
    }

    const latest = state.events[0];
    return [
      {
        id: "next",
        title: task?.title || bi("完成一次 10 分钟练习", "Complete a 10-minute practice"),
        eyebrow: bi("下一步行动", "Next action"),
        status: bi("待开始", "Ready"),
        due: bi("今天", "Today"),
        done: 0,
        total: 1,
        tone: "blue",
        icon: "arrow",
      },
      {
        id: "practice",
        title: bi("复盘最近一次行动", "Review the latest action"),
        eyebrow: bi("上下文", "Context"),
        status: bi("待整理", "To review"),
        due: bi("10 分钟", "10 min"),
        done: 0,
        total: 1,
        tone: "mint",
        icon: "practice",
      },
      {
        id: "output",
        title: latest?.title || bi("保存一份复盘成果", "Keep one review output"),
        eyebrow: bi("成果", "Output"),
        status: bi("可复用", "Reusable"),
        due: latest ? formatDate(latest.createdAt, true) : bi("完成后生成", "After completion"),
        done: latest ? 1 : 0,
        total: 1,
        tone: "fog",
        icon: "assets",
      },
    ];
  }

  function updateTodayCarouselPauseButton() {
    const button = $("#todayCarouselPause");
    if (!button) return;
    button.setAttribute("aria-pressed", todayCarouselPaused ? "true" : "false");
    button.setAttribute(
      "aria-label",
      todayCarouselPaused ? bi("继续便签轮播", "Resume note carousel") : bi("暂停便签轮播", "Pause note carousel")
    );
    button.title = button.getAttribute("aria-label");
    button.innerHTML = `<svg aria-hidden="true"><use href="#icon-${todayCarouselPaused ? "play" : "pause"}"></use></svg>`;
  }

  function startTodayCarousel() {
    stopTodayCarousel();
    updateTodayCarouselPauseButton();
    if (
      todayCarouselPaused ||
      todayCarouselHovered ||
      activeView !== "today" ||
      document.hidden ||
      document.body.classList.contains("landing-active") ||
      todayCarouselItems.length < 2
    ) {
      return;
    }
    todayCarouselTimer = setInterval(() => {
      if (document.hidden || activeView !== "today" || todayCarouselHovered || todayCarouselPaused) return;
      todayCarouselIndex = (todayCarouselIndex + 1) % todayCarouselItems.length;
      renderTodayNotes();
    }, 4800);
  }

  function stopTodayCarousel() {
    if (todayCarouselTimer) {
      clearInterval(todayCarouselTimer);
      todayCarouselTimer = null;
    }
  }

  function renderTodayNotes(task = pendingTask()) {
    const stage = $("#todayNoteStage");
    if (!stage) return;
    todayCarouselItems = buildTodayCarouselItems(task);
    if (todayCarouselIndex >= todayCarouselItems.length) todayCarouselIndex = 0;

    stage.innerHTML = todayCarouselItems
      .map((note, index) => {
        const offset = todayNoteOffset(index, todayCarouselIndex, todayCarouselItems.length);
        const active = offset === 0;
        const percent = Math.round((note.done / Math.max(note.total, 1)) * 100);
        return `
          <div class="today-note-slot" data-offset="${offset}" aria-hidden="${active ? "false" : "true"}">
            <button class="today-note-button" type="button" data-tone="${note.tone}" data-note-index="${index}" tabindex="${active ? "0" : "-1"}" aria-current="${active ? "true" : "false"}" aria-label="${esc(`${note.title}，${note.status}，${note.done}/${note.total}`)}">
              <span class="today-note-card__top">
                <span class="today-note-badge">
                  <svg aria-hidden="true"><use href="#icon-${note.icon}"></use></svg>
                  ${esc(note.status)}
                </span>
                <span class="today-note-card__count">${String(index + 1).padStart(2, "0")}</span>
              </span>
              <span class="today-note-card__body">
                <span class="today-note-card__eyebrow">${esc(note.eyebrow)}</span>
                <strong>${esc(note.title)}</strong>
              </span>
              <span class="today-note-card__foot">
                <span>${esc(note.due)} · ${note.done}/${note.total}</span>
                <span class="today-note-progress" aria-hidden="true"><i style="--done:${percent}%"></i></span>
              </span>
            </button>
          </div>`;
      })
      .join("");

    const dots = $("#todayNoteDots");
    if (dots) {
      dots.innerHTML = todayCarouselItems
        .map(
          (note, index) =>
            `<button class="today-note-dot ${index === todayCarouselIndex ? "is-active" : ""}" type="button" data-note-dot="${index}" aria-label="${esc(bi(`查看第 ${index + 1} 张便签`, `View note ${index + 1}`))}" aria-current="${index === todayCarouselIndex ? "true" : "false"}"></button>`
        )
        .join("");
    }

    const status = $("#todayNoteStatus");
    if (status) {
      status.textContent = bi(
        `${todayCarouselIndex + 1} / ${todayCarouselItems.length}`,
        `${todayCarouselIndex + 1} / ${todayCarouselItems.length}`
      );
    }
    startTodayCarousel();
  }

  async function loadPersonalization() {
    if (!currentUser) {
      personalMemory = null;
      applyPersonalization();
      return;
    }
    try {
      const data = await api(`/api/personalization/context?lang=${lang()}`);
      personalMemory = data.personalized ? data : null;
    } catch {
      personalMemory = null;
    }
    applyPersonalization();
  }

  function schedulePersonalizationRefresh() {
    clearTimeout(personalizationTimer);
    personalizationTimer = setTimeout(() => loadPersonalization(), 900);
  }

  function proactivePlanSnapshot() {
    return state.plans
      .filter((plan) => !plan.archived)
      .slice(0, 20)
      .map((plan) => ({
        id: plan.id,
        title: plan.title,
        due: plan.due,
        priority: Boolean(plan.priority),
        done: (plan.tasks || []).filter((task) => task.done).length,
        total: (plan.tasks || []).length,
      }));
  }

  function proactiveResearchSnapshot() {
    const project = researchProject;
    const gaps = project?.gaps || [];
    const selectedGap =
      selectedResearchGap !== "" ? gaps[Number(selectedResearchGap)] : null;
    return {
      has_project: Boolean(project),
      project_id: project?.id || "",
      question: project?.question || $("#researchQuestion")?.value || "",
      source_count: project?.sources?.length || 0,
      has_review: Boolean(project?.review),
      gap_count: gaps.length,
      first_gap: selectedGap?.question || gaps[0]?.question || "",
    };
  }

  function proactiveDataSnapshot() {
    return {
      has_dataset: Boolean(dataset),
      dataset_id: dataset?.dataset_id || "",
      filename: dataset?.filename || "",
      quality_score: Number(currentDataProfile?.score || 0),
      issue_count: currentIssues.length,
      question: $("#dataQuestion")?.value || "",
    };
  }

  function localProactiveInsights() {
    const insights = [];
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const nextPlan = state.plans
      .filter((plan) => !plan.archived && !planComplete(plan) && plan.due)
      .sort((left, right) => new Date(left.due) - new Date(right.due))[0];
    if (nextPlan) {
      const due = new Date(`${nextPlan.due}T18:00:00`);
      const days = Math.ceil((due - today) / 86400000);
      if (days <= 3) {
        const total = Math.max(nextPlan.tasks?.length || 1, 1);
        const done = (nextPlan.tasks || []).filter((task) => task.done).length;
        insights.push({
          id: `local_deadline_${nextPlan.id}`,
          category: "deadline",
          title: days < 0
            ? bi(`已过期：${nextPlan.title}`, `Overdue: ${nextPlan.title}`)
            : days === 0
              ? bi(`今天到期：${nextPlan.title}`, `Due today: ${nextPlan.title}`)
              : bi(`截止临近：${nextPlan.title}`, `Due soon: ${nextPlan.title}`),
          body: bi(
            `目前完成 ${done}/${total} 步。Pilo 建议先推进下一项可验证动作。`,
            `${done}/${total} steps are complete. Pilo suggests the next verifiable action first.`
          ),
          reason: bi("来自当前任务与截止日期", "Based on the active task and deadline"),
          module: "plan",
          action_label: bi("继续这项任务", "Continue this task"),
          action: { module: "plan", title: nextPlan.title, plan_id: nextPlan.id },
          severity: days <= 1 ? 5 : 4,
          evidence: [nextPlan.due, `${done}/${total}`],
        });
      }
    }
    if (dataset && currentDataProfile && (currentDataProfile.score < 75 || currentIssues.length)) {
      insights.push({
        id: `local_data_${dataset.dataset_id}`,
        category: "data_quality",
        title: bi("数据仍有待核验的问题", "The dataset still needs verification"),
        body: bi(
          `质量分为 ${currentDataProfile.score}，发现 ${currentIssues.length} 个问题。`,
          `Quality is ${currentDataProfile.score}, with ${currentIssues.length} open issues.`
        ),
        reason: bi("来自本地数据质量扫描", "From the local data-quality scan"),
        module: "data",
        action_label: bi("打开数据核验", "Open data checks"),
        action: { module: "data", query: $("#dataQuestion")?.value || "" },
        severity: currentDataProfile.score < 60 ? 4 : 3,
        evidence: [
          bi(`质量分 ${currentDataProfile.score}`, `Quality ${currentDataProfile.score}`),
          bi(`${currentIssues.length} 个问题`, `${currentIssues.length} issues`),
        ],
      });
    }
    if (researchProject?.sources?.length && !researchProject.review) {
      insights.push({
        id: `local_research_${researchProject.id}`,
        category: "research_next",
        title: bi("文献资料已经可以开始综合", "The sources are ready for synthesis"),
        body: bi(
          `已经导入 ${researchProject.sources.length} 条来源，但还没有生成综述。`,
          `${researchProject.sources.length} sources are ready, but no review has been generated.`
        ),
        reason: bi("来自研究项目进度", "From research-project progress"),
        module: "research",
        action_label: bi("继续生成综述", "Continue the review"),
        action: { module: "research", query: researchProject.question || "" },
        severity: 3,
        evidence: [
          bi(`${researchProject.sources.length} 篇来源`, `${researchProject.sources.length} sources`),
        ],
      });
    }
    if (!state.events.length) {
      insights.push({
        id: "local_first_practice",
        category: "next_action",
        title: bi("先建立第一条能力证据", "Create the first capability evidence"),
        body: bi(
          "完成一次短练习，Pilo 才能根据真实表现开始主动提醒。",
          "Complete a short round so Pilo can begin proactive guidance from real evidence."
        ),
        reason: bi("当前没有训练事件", "No training events yet"),
        module: "practice",
        action_label: bi("开始一次短练习", "Start a short round"),
        action: { module: "practice", track: "interview", mode: "focus" },
        severity: 2,
        evidence: [bi("尚无训练记录", "0 events")],
      });
    }
    const policy = profileData().preferences?.proactivity || "balanced";
    const limit = policy === "quiet" ? 1 : policy === "active" ? 4 : 3;
    return insights
      .filter((item) => policy !== "quiet" || item.severity >= 4)
      .sort((left, right) => right.severity - left.severity)
      .slice(0, limit);
  }

  function proactiveCategoryLabel(category) {
    return {
      deadline: bi("截止风险", "Deadline"),
      data_quality: bi("数据核验", "Data quality"),
      research_next: bi("研究推进", "Research"),
      knowledge_gap: bi("重复盲点", "Knowledge gap"),
      capability_gap: bi("能力短板", "Capability"),
      follow_up: bi("复测提醒", "Retest"),
      profile_gap: bi("资料补齐", "Profile"),
      next_action: bi("下一步", "Next step"),
    }[category] || bi("主动发现", "Insight");
  }

  function proactivePolicyLabel(policy) {
    return {
      balanced: bi("均衡主动", "Balanced"),
      active: bi("积极主动", "Active"),
      quiet: bi("仅在重要时", "Important only"),
    }[policy] || bi("均衡主动", "Balanced");
  }

  function applyProactiveCues() {
    const selectors = {
      practice: "#practiceMemoryCue",
      research: "#researchMemoryCue",
      data: "#dataMemoryCue",
    };
    Object.entries(selectors).forEach(([module, selector]) => {
      const cue = $(selector);
      if (!cue) return;
      const insight = proactiveInsights.find((item) => item.module === module);
      cue.classList.toggle("is-proactive", Boolean(insight));
      if (insight) {
        cue.hidden = false;
        cue.textContent = bi(`Pilo 主动：${insight.title}`, `Pilo noticed: ${insight.title}`);
        cue.title = insight.body || insight.reason || "";
      }
    });
  }

  function updateProactiveBadge() {
    const badge = $("#memoryPetInsightBadge");
    if (!badge) return;
    badge.textContent = String(proactiveInsights.length);
    badge.hidden = proactiveInsights.length === 0;
  }

  function renderProactiveInsights(policy = profileData().preferences?.proactivity || "balanced") {
    const board = $("#proactiveBoard");
    const grid = $("#proactiveGrid");
    if (!board || !grid) return;
    board.hidden = proactiveInsights.length === 0;
    grid.innerHTML = proactiveInsights.map((insight, index) => `
      <article class="proactive-insight" data-proactive-id="${esc(insight.id)}" data-severity="${Number(insight.severity || 1)}">
        <div class="proactive-insight__top">
          <span>${esc(proactiveCategoryLabel(insight.category))}</span>
          <b>${String(index + 1).padStart(2, "0")}</b>
        </div>
        <h3>${esc(insight.title)}</h3>
        <p>${esc(insight.body)}</p>
        ${insight.reason ? `<div class="proactive-insight__reason">${esc(insight.reason)}</div>` : ""}
        ${insight.evidence?.length ? `<div class="proactive-insight__evidence">${insight.evidence.map((item) => `<span>${esc(item)}</span>`).join("")}</div>` : ""}
        <div class="proactive-insight__actions">
          <button class="is-primary" type="button" data-proactive-open="${esc(insight.id)}">
            <svg aria-hidden="true"><use href="#icon-arrow"></use></svg>
            <span>${esc(insight.action_label || bi("执行建议", "Take action"))}</span>
          </button>
          <button type="button" data-proactive-dismiss="${esc(insight.id)}">${bi("稍后", "Later")}</button>
        </div>
      </article>`).join("");
    $("#proactiveMeta").textContent = bi(
      `${proactiveInsights.length} 项 · ${proactivePolicyLabel(policy)}`,
      `${proactiveInsights.length} insights · ${proactivePolicyLabel(policy)}`
    );
    applyProactiveCues();
    updateProactiveBadge();
    if (!assistantMessages.length) renderAssistantLogs();
  }

  async function loadProactiveInsights({ silent = false } = {}) {
    if (proactiveRefreshInFlight) return;
    const refreshButton = $("#refreshProactiveButton");
    proactiveRefreshInFlight = true;
    refreshButton?.classList.add("is-loading");
    if (refreshButton) refreshButton.disabled = true;
    try {
      if (!currentUser) {
        proactiveInsights = localProactiveInsights();
      } else {
        const data = await api("/api/assistant/proactive", {
          method: "POST",
          body: {
            lang: lang(),
            plans: proactivePlanSnapshot(),
            research: proactiveResearchSnapshot(),
            data: proactiveDataSnapshot(),
          },
        });
        if (data.code === -1) throw new Error(data.error);
        proactiveInsights = Array.isArray(data.insights) ? data.insights : [];
      }
    } catch (error) {
      proactiveInsights = localProactiveInsights();
      if (!silent) toast(error.message, "error");
    } finally {
      proactiveRefreshInFlight = false;
      refreshButton?.classList.remove("is-loading");
      if (refreshButton) refreshButton.disabled = false;
      renderProactiveInsights();
    }
  }

  function scheduleProactiveRefresh(delay = 1300) {
    clearTimeout(proactiveRefreshTimer);
    proactiveRefreshTimer = setTimeout(
      () => loadProactiveInsights({ silent: true }),
      delay
    );
  }

  async function recordProactiveFeedback(insight, action) {
    if (!currentUser || !insight) return;
    await api("/api/assistant/proactive/feedback", {
      method: "POST",
      body: {
        insight_id: insight.id,
        category: insight.category,
        action,
      },
    }).catch(() => {});
  }

  function removeProactiveInsight(insightId) {
    proactiveInsights = proactiveInsights.filter((item) => item.id !== insightId);
    renderProactiveInsights();
  }

  function executeProactiveInsight(insight) {
    if (!insight) return;
    const action = insight.action || {};
    const module = action.module || insight.module;
    recordProactiveFeedback(insight, "accepted");
    removeProactiveInsight(insight.id);
    if (module === "practice") {
      practiceTrack = action.track || "interview";
      practiceMode = action.mode || "focus";
      renderTracks();
      updateRolePanel();
      setView("practice");
      setStatus(bi("Pilo 已按主动建议准备训练", "Pilo prepared the suggested practice"), "saved");
      return;
    }
    if (module === "research") {
      if (action.query) $("#researchQuestion").value = action.query;
      setView("research");
      setStatus(bi("Pilo 已定位到建议的研究问题", "Pilo opened the suggested research question"), "saved");
      return;
    }
    if (module === "data") {
      if (action.query) $("#dataQuestion").value = action.query;
      setView("data");
      setStatus(bi("Pilo 已定位到建议的数据核验", "Pilo opened the suggested data check"), "saved");
      return;
    }
    if (module === "plan") {
      setView("plan");
      if (action.plan_id) {
        requestAnimationFrame(() => {
          const node = document.querySelector(`[data-plan-id="${CSS.escape(action.plan_id)}"]`);
          node?.scrollIntoView({ behavior: "smooth", block: "center" });
        });
      } else {
        $("#planFormPanel").hidden = false;
        setPlanCreateMode("system");
        $("#goalTitle").value = action.title || "";
      }
      setStatus(bi("Pilo 已打开建议任务", "Pilo opened the suggested task"), "saved");
      return;
    }
    if (module === "profile") {
      openProfileEditor();
    }
  }

  function applyPersonalization() {
    const recommendations = personalMemory?.recommendations;
    const cues = [
      ["#practiceMemoryCue", recommendations?.practice],
      ["#researchMemoryCue", recommendations?.research],
      ["#dataMemoryCue", recommendations?.data],
    ];
    cues.forEach(([selector, recommendation]) => {
      const cue = $(selector);
      if (!cue) return;
      cue.hidden = !recommendation;
      cue.textContent = recommendation?.title || "";
      cue.title = recommendation?.reason || "";
    });
    if (recommendations?.practice && !practice) {
      practiceTrack = recommendations.practice.track || practiceTrack;
      practiceMode = recommendations.practice.mode || practiceMode;
      $$("#practiceMode button").forEach((button) => {
        button.classList.toggle("is-active", button.dataset.mode === practiceMode);
      });
      renderTracks();
      updateRolePanel();
    }
    if (recommendations?.data?.chart_type) {
      preferredDataChart = recommendations.data.chart_type;
    }
    updateProfileDisplay();
    renderAssistantMemoryPanel();
    renderToday();
    applyProactiveCues();
  }

  function assistantEmptyHtml() {
    return `
      <div class="assistant-empty">
        <strong>${currentUser ? bi("我已经接入你的个人记忆", "Your personal memory is connected") : bi("登录后启用个人记忆", "Sign in to activate personal memory")}</strong>
        <p>${currentUser
          ? bi(
            `当前索引 ${personalId()}。我已主动扫描 ${proactiveInsights.length} 条需要关注的事项，也可以回答偏好、项目、能力与下一步。`,
            `Memory index ${personalId()}. I proactively found ${proactiveInsights.length} items worth attention and can also recall preferences, projects, capabilities, and next steps.`
          )
          : bi("小忆使用独立登录账号中的长期记忆，不会把不同用户的信息混在一起。", "Pilo uses long-term memory stored under your account and never mixes different users.")}</p>
      </div>`;
  }

  function assistantMemoryById(memoryId) {
    const id = String(memoryId || "");
    if (id.startsWith("record:")) {
      const recordId = id.slice(7);
      return assistantMemoryRecords.find((item) => item.id === recordId) || null;
    }
    if (id.startsWith("fact:")) {
      const factKey = id.slice(5);
      const labels = {
        profession: bi("职业", "Profession"),
        industry: bi("行业", "Industry"),
        career_stage: bi("阶段", "Stage"),
        focus_goal: bi("目标", "Goal"),
        practice_track: bi("陪练偏好", "Practice preference"),
        research_focus: bi("研究偏好", "Research preference"),
        data_focus: bi("数据偏好", "Data preference"),
        memory_style: bi("记忆节奏", "Memory pace"),
        preferred_chart: bi("偏好图表", "Preferred chart"),
        response_style: bi("回答风格", "Response style"),
        interests: bi("关注领域", "Interests"),
      };
      return {
        title: labels[factKey] || factKey,
        content: personalMemory?.preferences?.[factKey] || profileData()?.[factKey] || "",
      };
    }
    return personalMemory?.recalled_memories?.find((item) => item.id === id) || null;
  }

  function assistantMessageHtml(message) {
    const role = message.role || "assistant";
    if (role === "user") {
      return `<article class="assistant-message is-user" data-assistant-message-id="${esc(message.id || "")}"><p>${esc(message.content || "")}</p></article>`;
    }
    const memories = message.memories?.length
      ? message.memories
      : (message.memory_ids || []).map(assistantMemoryById).filter(Boolean);
    const action = message.action || {};
    const actionButton = action.type === "navigate"
      ? `<button class="is-primary" type="button" data-assistant-action="${esc(action.module || "")}" data-assistant-query="${esc(action.query || action.title || "")}" data-assistant-track="${esc(action.track || "")}" data-assistant-mode="${esc(action.mode || "")}">${esc(action.label || bi("打开模块", "Open module"))}</button>`
      : "";
    const analysisChoices = action.type === "choose_data_analysis" && Array.isArray(action.candidates)
      ? `<div class="assistant-analysis-choices">${action.candidates.map((item) => `
          <button type="button" data-assistant-analysis="${esc(item.id)}" data-assistant-query="${esc(action.query || "")}">
            <strong>${esc(item.label || item.title || "")}</strong>
            <small>${esc(item.dataset_name || item.summary || "")}</small>
          </button>`).join("")}</div>`
      : "";
    const feedback = message.id
      ? `<button type="button" class="${message.feedback === "helpful" ? "is-selected" : ""}" data-assistant-rating="helpful" data-assistant-message-id="${esc(message.id)}">${bi("有用", "Helpful")}</button>
         <button type="button" class="${message.feedback === "unhelpful" ? "is-selected" : ""}" data-assistant-rating="unhelpful" data-assistant-message-id="${esc(message.id)}">${bi("没帮助", "Not useful")}</button>`
      : "";
    return `
      <article class="assistant-message" data-assistant-answer data-assistant-message-id="${esc(message.id || "")}">
        <div class="assistant-rich-text">${assistantContentHtml(message.content || message.text || "")}</div>
        ${memories.length ? `<div class="assistant-memory-trace">${memories.slice(0, 5).map((item) => `<span title="${esc(item.content || "")}">${esc(item.title || item.content || "")}</span>`).join("")}</div>` : ""}
        ${analysisChoices}
        ${(actionButton || feedback) ? `<div class="assistant-message-actions">${actionButton}${feedback}</div>` : ""}
      </article>`;
  }

  function assistantContentHtml(content) {
    const cleaned = String(content || "")
      .replace(/\\\*/g, "")
      .replace(/\*+/g, "")
      .replace(/^\s{0,3}#{1,6}\s*/gm, "")
      .trim();
    if (!cleaned) return "<p></p>";
    const lines = cleaned.split(/\r?\n/);
    const html = [];
    let index = 0;
    while (index < lines.length) {
      const line = lines[index].trim();
      if (!line) {
        index += 1;
        continue;
      }
      if (line.includes("|") && index + 1 < lines.length && /^\s*\|?[\s:|-]+\|?\s*$/.test(lines[index + 1])) {
        const header = line.replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
        index += 2;
        const rows = [];
        while (index < lines.length && lines[index].includes("|")) {
          rows.push(lines[index].replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim()));
          index += 1;
        }
        html.push(`<div class="assistant-table-wrap"><table><thead><tr>${header.map((cell) => `<th>${esc(cell)}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${header.map((_cell, cellIndex) => `<td>${esc(row[cellIndex] || "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
        continue;
      }
      if (/^(?:[-•]|\d+[.、])\s+/.test(line)) {
        const items = [];
        while (index < lines.length && /^(?:[-•]|\d+[.、])\s+/.test(lines[index].trim())) {
          items.push(lines[index].trim().replace(/^(?:[-•]|\d+[.、])\s+/, ""));
          index += 1;
        }
        html.push(`<ul>${items.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`);
        continue;
      }
      const paragraph = [line];
      index += 1;
      while (index < lines.length) {
        const next = lines[index].trim();
        if (!next || next.includes("|") || /^(?:[-•]|\d+[.、])\s+/.test(next)) break;
        paragraph.push(next);
        index += 1;
      }
      html.push(`<p>${paragraph.map((part) => esc(part)).join("<br>")}</p>`);
    }
    return html.join("");
  }

  function renderAssistantLogs() {
    const html = assistantMessages.length
      ? assistantMessages.map(assistantMessageHtml).join("")
      : assistantEmptyHtml();
    $$("[data-assistant-log]").forEach((node) => {
      node.innerHTML = html;
      node.scrollTop = node.scrollHeight;
    });
  }

  function renderAssistantMemoryPanel() {
    const memoryCount = assistantStatus?.memory_count ?? assistantMemoryRecords.length;
    const helpful = assistantStatus?.helpful || 0;
    $$("#assistantMemoryId, #memoryPetContext").forEach((node) => {
      node.textContent = personalId();
    });
    $("#assistantMemoryCount").textContent = String(memoryCount);
    $("#assistantConversationCount").textContent = String(assistantStatus?.message_count || 0);
    $("#assistantHelpfulCount").textContent = String(helpful);
    $("#assistantTokenSaving").textContent = String(assistantSavedTokens);
    const engineText = assistantStatus?.local_model_configured
      ? bi("本地模型 + 记忆策略", "Local model + memory")
      : bi("本地记忆内核", "Local memory core");
    $("#assistantEngineState span").textContent = engineText;
    $("#petAssistantState span").textContent = currentUser
      ? bi(`${engineText}运行中`, `${engineText} active`)
      : bi("等待账号接入", "Waiting for account");
    $("#assistantCoreNote").textContent = currentUser
      ? (assistantStatus?.local_model_configured
        ? bi(`已训练 ${assistantStatus?.learned_weights || 0} 条记忆权重，并会随采用与反馈继续调整。`, `${assistantStatus?.learned_weights || 0} memory weights trained and adapting through feedback.`)
        : bi(`本地记忆策略已训练 ${assistantStatus?.learned_weights || 0} 条权重；配置本地模型后可扩展通用问答。`, `${assistantStatus?.learned_weights || 0} local memory weights trained. A local model can extend open-domain answers.`))
      : bi("登录后启用跨模块长期记忆。", "Sign in to activate cross-module memory.");
    const capabilities = (personalMemory?.capabilities || []).slice(0, 4);
    $("#assistantCapabilities").innerHTML = capabilities.length
      ? capabilities.map((item) => `<div class="profile-memory-bar"><span>${esc(item.label)}</span><i style="--score:${Number(item.score) || 0}%"></i><b>${Number(item.score) || 0}</b></div>`).join("")
      : `<div class="profile-memory-bar"><span>${bi("记忆索引", "Memory index")}</span><i style="--score:0%"></i><b>—</b></div>`;
    const memories = assistantMemoryRecords.slice(0, 12);
    $("#assistantMemoryList").innerHTML = memories.length
      ? memories.map((item) => `<div class="memory-core-item" data-memory-item="${esc(item.id)}"><div><strong>${esc(item.title)}</strong><span>${esc(item.content)}</span></div><span class="memory-core-item__actions"><b>${Math.round(Number(item.learned_weight || 1) * 100)}%</b><button type="button" data-edit-memory="${esc(item.id)}" aria-label="${bi("编辑这条记忆", "Edit this memory")}"><svg aria-hidden="true"><use href="#icon-edit"></use></svg></button><button type="button" data-delete-memory="${esc(item.id)}" aria-label="${bi("删除这条记忆", "Delete this memory")}">×</button></span></div>`).join("")
      : `<div class="memory-core-empty">${bi("尚未形成长期记忆。可以在对话里说“记住……”。", "No long-term memories yet. Say “remember…” in the conversation.")}</div>`;
  }

  async function loadAssistantStatus() {
    if (!currentUser) {
      assistantStatus = null;
      assistantMemoryRecords = [];
      renderAssistantMemoryPanel();
      return;
    }
    try {
      assistantStatus = await api("/api/assistant/status");
      assistantMemoryRecords = assistantStatus.memories || [];
      assistantSavedTokens = Number(assistantStatus.tokens_saved || assistantSavedTokens);
    } catch {
      assistantStatus = null;
      assistantMemoryRecords = [];
    }
    renderAssistantMemoryPanel();
    renderAssistantLogs();
  }

  function piloProjectContext() {
    if (activeView === "data" && dataset?.dataset_id) {
      return {
        key: `dataset:${dataset.dataset_id}`,
        label: dataset.filename || bi("当前数据", "Current dataset"),
      };
    }
    if (activeView === "research" && researchProject?.id) {
      return {
        key: `research:${researchProject.id}`,
        label: researchProject.title || bi("研究项目", "Research project"),
      };
    }
    if (activeView === "practice") {
      const track = tracks().find((item) => item.id === practiceTrack);
      if (track) {
        return {
          key: `practice:${practiceTrack}`,
          label: track[lang()] || track.zh || bi("实战陪练", "Practice"),
        };
      }
    }
    return { key: "", label: "" };
  }

  function piloThreadKind() {
    return ["today", "memory", "practice", "data", "research", "plan"].includes(activeView)
      ? activeView
      : "general";
  }

  function piloThreadIcon(kind) {
    return {
      today: "today",
      memory: "layers",
      practice: "practice",
      data: "data",
      research: "research",
      plan: "plan",
      general: "chat",
    }[kind] || "chat";
  }

  function piloThreadTime(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    const now = new Date();
    if (date.toDateString() === now.toDateString()) {
      return new Intl.DateTimeFormat(lang() === "en" ? "en-US" : "zh-CN", {
        hour: "2-digit",
        minute: "2-digit",
      }).format(date);
    }
    return new Intl.DateTimeFormat(lang() === "en" ? "en-US" : "zh-CN", {
      month: "numeric",
      day: "numeric",
    }).format(date);
  }

  function piloThreadButtonHtml(thread) {
    return `
      <button class="pilo-thread-item ${assistantCurrentThread?.id === thread.id ? "is-active" : ""} ${thread.pinned ? "is-pinned" : ""}" type="button" data-pilo-thread="${esc(thread.id)}" aria-current="${assistantCurrentThread?.id === thread.id ? "page" : "false"}">
        <span><svg aria-hidden="true"><use href="#icon-${piloThreadIcon(thread.kind)}"></use></svg></span>
        <strong>${esc(thread.title || bi("新对话", "New conversation"))}</strong>
        <time>${esc(piloThreadTime(thread.last_message_at))}</time>
      </button>`;
  }

  function renderAssistantThreads() {
    const list = $("#piloThreadList");
    if (!list) return;
    $("#piloThreadTitle").textContent = assistantCurrentThread?.title || "";
    if (!assistantThreads.length) {
      list.innerHTML = `<div class="pilo-search-empty">${bi("还没有历史对话", "No conversations yet")}</div>`;
      return;
    }
    const pinned = assistantThreads.filter((thread) => thread.pinned);
    const regular = assistantThreads.filter((thread) => !thread.pinned);
    const projectGroups = new Map();
    const recent = [];
    regular.forEach((thread) => {
      if (thread.project_label) {
        const key = thread.project_label;
        if (!projectGroups.has(key)) projectGroups.set(key, []);
        projectGroups.get(key).push(thread);
      } else {
        recent.push(thread);
      }
    });
    const sections = [];
    if (pinned.length) {
      sections.push(`<section class="pilo-thread-group"><strong>${bi("置顶", "Pinned")}</strong>${pinned.map(piloThreadButtonHtml).join("")}</section>`);
    }
    projectGroups.forEach((items, label) => {
      sections.push(`<section class="pilo-thread-group"><strong>${esc(label)}</strong>${items.map(piloThreadButtonHtml).join("")}</section>`);
    });
    if (recent.length) {
      sections.push(`<section class="pilo-thread-group"><strong>${bi("最近", "Recent")}</strong>${recent.map(piloThreadButtonHtml).join("")}</section>`);
    }
    list.innerHTML = sections.join("");
  }

  function piloSearchSnippet(content, query) {
    const text = String(content || "").replace(/\s+/g, " ").trim();
    const index = text.toLowerCase().indexOf(String(query || "").toLowerCase());
    if (index < 0) return text.slice(0, 90);
    const start = Math.max(0, index - 32);
    return `${start ? "…" : ""}${text.slice(start, start + 120)}${start + 120 < text.length ? "…" : ""}`;
  }

  function renderPiloSearchResults(data, query) {
    const node = $("#piloThreadSearchResults");
    const list = $("#piloThreadList");
    if (!node || !list) return;
    const threads = (data.threads || []).slice(0, 4);
    const messages = (data.messages || []).slice(0, 10);
    if (!threads.length && !messages.length) {
      node.innerHTML = `<div class="pilo-search-empty">${bi("没有找到相关对话或消息", "No matching conversations or messages")}</div>`;
      node.hidden = false;
      list.hidden = true;
      return;
    }
    node.innerHTML = `
      ${threads.map((thread) => `
        <button class="pilo-search-result" type="button" data-pilo-search-thread="${esc(thread.id)}">
          <strong>${bi("对话", "Conversation")} · ${esc(thread.title || "")}</strong>
          <span>${esc(thread.project_label || thread.summary || "")}</span>
        </button>`).join("")}
      ${messages.map((message) => `
        <button class="pilo-search-result" type="button" data-pilo-search-message="${esc(message.id)}" data-pilo-search-message-thread="${esc(message.thread_id)}">
          <strong>${message.role === "user" ? bi("你", "You") : "Pilo"} · ${esc(message.thread_title || "")}</strong>
          <span>${esc(piloSearchSnippet(message.content, query))}</span>
        </button>`).join("")}`;
    node.hidden = false;
    list.hidden = true;
  }

  async function searchPiloThreads(query) {
    const text = String(query || "").trim();
    const node = $("#piloThreadSearchResults");
    const list = $("#piloThreadList");
    if (!node || !list) return;
    if (!text) {
      node.hidden = true;
      node.innerHTML = "";
      list.hidden = false;
      return;
    }
    try {
      const data = await api(`/api/assistant/search?q=${encodeURIComponent(text)}&limit=40`);
      renderPiloSearchResults(data, text);
    } catch (error) {
      node.innerHTML = `<div class="pilo-search-empty">${esc(error.message)}</div>`;
      node.hidden = false;
      list.hidden = true;
    }
  }

  async function loadAssistantThreads() {
    if (!currentUser) {
      assistantThreads = [];
      assistantCurrentThread = null;
      renderAssistantThreads();
      return null;
    }
    try {
      const data = await api("/api/assistant/threads?limit=80");
      assistantThreads = data.threads || [];
      const storedId = (() => {
        try {
          return localStorage.getItem("mindpile-active-thread") || "";
        } catch {
          return "";
        }
      })();
      const preferredId = assistantCurrentThread?.id || storedId;
      assistantCurrentThread = assistantThreads.find((thread) => thread.id === preferredId)
        || assistantThreads[0]
        || null;
      if (assistantCurrentThread) {
        try {
          localStorage.setItem("mindpile-active-thread", assistantCurrentThread.id);
        } catch {}
      }
    } catch {
      assistantThreads = [];
      assistantCurrentThread = null;
    }
    renderAssistantThreads();
    return assistantCurrentThread;
  }

  function locateAssistantMessage(messageId) {
    if (!messageId) return;
    const run = (attempt = 0) => {
      const panel = $(".memory-pet-panel");
      const node = panel?.querySelector(`[data-assistant-message-id="${CSS.escape(messageId)}"]`);
      if (!node) {
        if (attempt < 6) setTimeout(() => run(attempt + 1), 80);
        return;
      }
      node.scrollIntoView({ behavior: "smooth", block: "center" });
      node.classList.add("is-located");
      setTimeout(() => node.classList.remove("is-located"), 2800);
    };
    setTimeout(run, 60);
  }

  async function loadAssistantHistory(threadId = "") {
    if (!currentUser) {
      assistantMessages = [];
      assistantThreads = [];
      assistantCurrentThread = null;
      renderAssistantThreads();
      renderAssistantLogs();
      return;
    }
    if (!assistantThreads.length) await loadAssistantThreads();
    const targetId = String(threadId || assistantCurrentThread?.id || "");
    try {
      const query = targetId ? `&thread_id=${encodeURIComponent(targetId)}` : "";
      const data = await api(`/api/assistant/history?limit=200${query}`);
      assistantMessages = (data.messages || []).map((message) => ({
        ...message,
        memory_ids: message.memory_ids || [],
      }));
      if (data.thread) {
        assistantCurrentThread = data.thread;
        const index = assistantThreads.findIndex((thread) => thread.id === data.thread.id);
        if (index >= 0) assistantThreads[index] = data.thread;
        else assistantThreads.unshift(data.thread);
        try {
          localStorage.setItem("mindpile-active-thread", data.thread.id);
        } catch {}
      }
    } catch {
      assistantMessages = [];
    }
    renderAssistantThreads();
    renderAssistantLogs();
    if (assistantLocateMessageId) {
      const messageId = assistantLocateMessageId;
      assistantLocateMessageId = "";
      locateAssistantMessage(messageId);
    }
  }

  async function switchPiloThread(threadId, locateMessageId = "") {
    const thread = assistantThreads.find((item) => item.id === threadId) || { id: threadId };
    assistantCurrentThread = thread;
    assistantLocateMessageId = locateMessageId;
    clearTimeout(assistantSearchTimer);
    $("#piloThreadSearchInput").value = "";
    $("#piloThreadSearchResults").hidden = true;
    $("#piloThreadSearchResults").innerHTML = "";
    $("#piloThreadList").hidden = false;
    renderAssistantThreads();
    await loadAssistantHistory(threadId);
  }

  async function createPiloThread() {
    if (!currentUser) {
      openAuth("login");
      return;
    }
    const project = piloProjectContext();
    try {
      const data = await api("/api/assistant/threads", {
        method: "POST",
        body: {
          title: bi("新对话", "New conversation"),
          kind: piloThreadKind(),
          project_key: project.key,
          project_label: project.label,
        },
      });
      if (data.code === -1) throw new Error(data.error);
      assistantThreads.unshift(data.thread);
      assistantCurrentThread = data.thread;
      assistantMessages = [];
      try {
        localStorage.setItem("mindpile-active-thread", data.thread.id);
      } catch {}
      renderAssistantThreads();
      renderAssistantLogs();
      $("#piloThreadSearchInput").value = "";
      $("#piloThreadSearchResults").hidden = true;
      $("#piloThreadList").hidden = false;
      if (window.matchMedia("(max-width: 900px)").matches) togglePiloSidebar(false);
      setTimeout(() => $("#petAssistantInput")?.focus(), 50);
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function updatePiloSidebarState() {
    const panel = $(".memory-pet-panel");
    if (!panel) return;
    const expanded = panel.classList.contains("is-expanded");
    const open = panel.classList.contains("is-thread-open")
      || (expanded && !panel.classList.contains("is-sidebar-collapsed"));
    $("#piloThreadToggleButton")?.setAttribute("aria-pressed", String(open));
  }

  function togglePiloSidebar(force = null) {
    const panel = $(".memory-pet-panel");
    if (!panel) return;
    const expanded = panel.classList.contains("is-expanded");
    if (expanded) {
      const currentlyOpen = !panel.classList.contains("is-sidebar-collapsed");
      const nextOpen = force === null ? !currentlyOpen : Boolean(force);
      panel.classList.toggle("is-sidebar-collapsed", !nextOpen);
      panel.classList.remove("is-thread-open");
    } else {
      const currentlyOpen = panel.classList.contains("is-thread-open");
      const nextOpen = force === null ? !currentlyOpen : Boolean(force);
      panel.classList.toggle("is-thread-open", nextOpen);
    }
    updatePiloSidebarState();
  }

  function memoryCategoryOptions() {
    return memoryCategoryData && Object.keys(memoryCategoryData).length
      ? memoryCategoryData
      : {
        profile: { zh: "关于我", en: "About me" },
        preference: { zh: "偏好与习惯", en: "Preferences" },
        goal: { zh: "目标与项目", en: "Goals" },
        relationship: { zh: "人物与关系", en: "Relationships" },
        event: { zh: "经历与状态", en: "Events" },
        state: { zh: "近期状态", en: "Current state" },
        growth: { zh: "成长与反馈", en: "Growth" },
        research: { zh: "研究与文献", en: "Research" },
        data: { zh: "数据与分析", en: "Data" },
      };
  }

  function memoryCategoryLabel(key) {
    const item = memoryCategoryOptions()[key];
    return item?.[lang()] || item?.zh || key || bi("未分类", "Uncategorised");
  }

  function memoryChangeLabel(type) {
    return {
      created: bi("新增", "Created"),
      updated: bi("更新", "Updated"),
      reinforced: bi("强化", "Reinforced"),
      resolved: bi("已解决", "Resolved"),
      archived: bi("已删除", "Deleted"),
    }[type] || type;
  }

  function memoryItemDate(item) {
    const date = new Date(item.last_used || item.created_at || 0);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function memoryDateRangeLabel(value = memoryLibraryDateRange) {
    return {
      today: bi("今天", "Today"),
      "7d": bi("最近 7 天", "Last 7 days"),
      "30d": bi("最近 30 天", "Last 30 days"),
      thisMonth: bi("本月", "This month"),
      lastMonth: bi("上月", "Last month"),
      all: bi("全部时间", "All time"),
    }[value] || bi("最近 30 天", "Last 30 days");
  }

  function memoryMatchesDateRange(item, range = memoryLibraryDateRange) {
    if (range === "all") return true;
    const date = memoryItemDate(item);
    if (!date) return false;
    const now = new Date();
    const start = new Date(now);
    start.setHours(0, 0, 0, 0);
    if (range === "today") {
      return date >= start && date < new Date(start.getTime() + 86400000);
    }
    if (range === "7d") {
      return date >= new Date(now.getTime() - 7 * 86400000);
    }
    if (range === "30d") {
      return date >= new Date(now.getTime() - 30 * 86400000);
    }
    if (range === "thisMonth") {
      return date.getFullYear() === now.getFullYear() && date.getMonth() === now.getMonth();
    }
    if (range === "lastMonth") {
      const previous = new Date(now.getFullYear(), now.getMonth() - 1, 1);
      return date.getFullYear() === previous.getFullYear() && date.getMonth() === previous.getMonth();
    }
    return true;
  }

  function filteredMemoryItems() {
    return memoryLibraryItems
      .filter((item) => memoryMatchesDateRange(item))
      .sort((left, right) => (memoryItemDate(right)?.getTime() || 0) - (memoryItemDate(left)?.getTime() || 0));
  }

  function memoryDateKey(item) {
    const date = memoryItemDate(item);
    if (!date) return "unknown";
    return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  }

  function memoryDateHeading(key) {
    if (key === "unknown") return bi("日期未知", "Unknown date");
    const date = new Date(`${key}T00:00:00`);
    const today = new Date();
    const todayKey = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
    const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
    const yesterdayKey = `${yesterday.getFullYear()}-${String(yesterday.getMonth() + 1).padStart(2, "0")}-${String(yesterday.getDate()).padStart(2, "0")}`;
    if (key === todayKey) return bi("今天", "Today");
    if (key === yesterdayKey) return bi("昨天", "Yesterday");
    return new Intl.DateTimeFormat(lang() === "en" ? "en-US" : "zh-CN", {
      year: date.getFullYear() === today.getFullYear() ? undefined : "numeric",
      month: "long",
      day: "numeric",
    }).format(date);
  }

  async function loadMemoryLibrary() {
    if (!currentUser) {
      openAuth("login");
      return;
    }
    try {
      const params = new URLSearchParams({
        category: memoryLibraryCategory,
        status: memoryLibraryStatus,
        q: memoryLibraryQuery,
        limit: "240",
      });
      const [memories, changes, status] = await Promise.all([
        api(`/api/assistant/memories?${params.toString()}`),
        api("/api/assistant/memory/changes?limit=80"),
        api("/api/assistant/status"),
      ]);
      memoryLibraryItems = memories.items || [];
      memoryCategoryData = memories.categories || memoryCategoryData;
      memoryLibraryChanges = changes.items || [];
      assistantStatus = status;
      renderMemoryLibrary();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function renderMemoryLibrary() {
    const categories = memoryCategoryOptions();
    const counts = assistantStatus?.category_counts || {};
    $("#memoryLibraryTotal").textContent = String(assistantStatus?.memory_total ?? assistantMemoryRecords.length);
    $("#memoryLibraryResolved").textContent = String(assistantStatus?.resolved_count || 0);
    $("#memoryLibraryChanges").textContent = String(memoryLibraryChanges.length);
    const filters = [
      { key: "", zh: "全部", en: "All", count: assistantStatus?.memory_total || 0 },
      ...Object.entries(categories).map(([key, item]) => ({
        key,
        zh: item.zh,
        en: item.en,
        count: counts[key] || 0,
      })),
    ];
    $("#memoryCategoryFilters").innerHTML = filters.map((item) => `
      <button type="button" class="${memoryLibraryCategory === item.key ? "is-active" : ""}" data-memory-category="${esc(item.key)}">
        <span>${esc(item[lang()] || item.zh)}</span><b>${Number(item.count) || 0}</b>
      </button>
    `).join("");
    $$("#memoryStatusFilter [data-memory-status]").forEach((button) => {
      button.classList.toggle("is-active", button.dataset.memoryStatus === memoryLibraryStatus);
    });
    $$("[data-memory-view]").forEach((button) => {
      button.classList.toggle("is-active", button.dataset.memoryView === memoryLibraryView);
    });
    $("#memoryDateFilter").value = memoryLibraryDateRange;
    const items = filteredMemoryItems();
    $("#memoryIndexTitle").textContent = memoryLibraryCategory
      ? `${memoryCategoryLabel(memoryLibraryCategory)} · ${memoryDateRangeLabel()}`
      : memoryDateRangeLabel();
    $("#memoryIndexCount").textContent = `${items.length} ${bi("条", "items")}`;
    if (!items.some((item) => String(item.id) === String(selectedMemoryId))) {
      selectedMemoryId = items[0]?.id || "";
    }
    renderMemoryLibraryList();
    renderMemoryDetail();
  }

  function renderMemoryLibraryList() {
    const node = $("#memoryLibraryList");
    const items = filteredMemoryItems();
    if (!items.length) {
      node.innerHTML = `<div class="memory-library-empty"><strong>${bi("没有符合条件的记忆", "No matching memories")}</strong><span>${bi("试试其他分类或搜索词。", "Try another category or search term.")}</span></div>`;
      return;
    }
    if (memoryLibraryView === "table") {
      node.innerHTML = `
        <div class="memory-table-wrap">
          <table class="memory-library-table">
            <thead><tr><th>${bi("记忆", "Memory")}</th><th>${bi("分类", "Category")}</th><th>${bi("更新", "Updated")}</th><th>${bi("状态", "Status")}</th></tr></thead>
            <tbody>${items.map((item) => `
              <tr class="${String(item.id) === String(selectedMemoryId) ? "is-selected" : ""}" data-memory-row="${esc(item.id)}" tabindex="0">
                <td><strong>${esc(item.title)}</strong><span>${esc(item.content)}</span></td>
                <td><span class="memory-category-badge">${esc(memoryCategoryLabel(item.category))}</span></td>
                <td>${esc(formatDate(item.last_used || item.created_at))}</td>
                <td>${esc(item.status === "active" ? bi("有效", "Active") : item.status === "resolved" ? bi("已解决", "Resolved") : bi("已删除", "Deleted"))}</td>
              </tr>`).join("")}</tbody>
          </table>
        </div>`;
    } else {
      const groups = items.reduce((result, item) => {
        const key = memoryDateKey(item);
        if (!result[key]) result[key] = [];
        result[key].push(item);
        return result;
      }, {});
      node.innerHTML = Object.entries(groups).map(([dateKey, groupItems]) => {
        const collapsed = collapsedMemoryDates.has(dateKey);
        return `
          <section class="memory-date-group ${collapsed ? "is-collapsed" : ""}" data-memory-date-group="${esc(dateKey)}">
            <button class="memory-date-group__head" type="button" data-memory-date-toggle="${esc(dateKey)}" aria-expanded="${collapsed ? "false" : "true"}">
              <span>${esc(memoryDateHeading(dateKey))}</span>
              <b>${groupItems.length}</b>
              <svg aria-hidden="true"><use href="#icon-chevron-right"></use></svg>
            </button>
            <div class="memory-date-group__body">
              ${groupItems.map((item) => `
                <button class="memory-library-row ${String(item.id) === String(selectedMemoryId) ? "is-selected" : ""}" type="button" data-memory-row="${esc(item.id)}">
                  <span class="memory-category-badge">${esc(memoryCategoryLabel(item.category))}</span>
                  <span class="memory-library-row__copy"><strong>${esc(item.title)}</strong><small>${esc(item.content)}</small></span>
                  <span class="memory-library-row__meta"><i class="${item.status === "active" ? "is-active" : ""}"></i></span>
                </button>
              `).join("")}
            </div>
          </section>`;
      }).join("");
    }
    $$("[data-memory-row]", node).forEach((row) => {
      const select = () => {
        selectedMemoryId = row.dataset.memoryRow;
        renderMemoryLibraryList();
        renderMemoryDetail();
        if (window.innerWidth <= 760) {
          requestAnimationFrame(() => $("#memoryDetailPanel")?.scrollIntoView({ behavior: "smooth", block: "start" }));
        }
      };
      row.addEventListener("click", select);
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          select();
        }
      });
    });
    $$("[data-memory-date-toggle]", node).forEach((button) => {
      button.addEventListener("click", () => {
        const key = button.dataset.memoryDateToggle;
        if (collapsedMemoryDates.has(key)) collapsedMemoryDates.delete(key);
        else collapsedMemoryDates.add(key);
        renderMemoryLibraryList();
      });
    });
  }

  function renderMemoryDetail() {
    const node = $("#memoryDetailPanel");
    const item = filteredMemoryItems().find((memory) => String(memory.id) === String(selectedMemoryId));
    if (!item) {
      node.innerHTML = `<div class="memory-detail-empty"><svg aria-hidden="true"><use href="#icon-layers"></use></svg><strong>${bi("选择一条记忆", "Select a memory")}</strong><span>${bi("查看来源、调整分类或标记已解决。", "Review its source, category, or status.")}</span></div>`;
      return;
    }
    const changes = memoryLibraryChanges.filter((change) => change.memory_id === item.id).slice(0, 5);
    node.innerHTML = `
      <form class="memory-detail-form" data-memory-detail-form>
        <header>
          <span class="memory-category-badge">${esc(memoryCategoryLabel(item.category))}</span>
          <strong>${esc(item.status === "active" ? bi("正在使用", "In use") : item.status === "resolved" ? bi("已解决", "Resolved") : bi("已删除", "Deleted"))}</strong>
        </header>
        <label><span>${bi("标题", "Title")}</span><input name="title" value="${esc(item.title)}" maxlength="120"></label>
        <label><span>${bi("内容", "Content")}</span><textarea name="content" rows="6" maxlength="1200">${esc(item.content)}</textarea></label>
        <div class="memory-detail-grid">
          <label><span>${bi("分类", "Category")}</span><select name="category">${Object.entries(memoryCategoryOptions()).map(([key, value]) => `<option value="${esc(key)}" ${key === item.category ? "selected" : ""}>${esc(value[lang()] || value.zh)}</option>`).join("")}</select></label>
          <label><span>${bi("状态", "Status")}</span><select name="status"><option value="active" ${item.status === "active" ? "selected" : ""}>${bi("有效", "Active")}</option><option value="resolved" ${item.status === "resolved" ? "selected" : ""}>${bi("已解决", "Resolved")}</option><option value="archived" ${item.status === "archived" ? "selected" : ""}>${bi("已删除", "Deleted")}</option></select></label>
        </div>
        <label class="memory-scope-toggle"><input name="practice_scope" type="checkbox" ${item.practice_scope ? "checked" : ""}><span>${bi("允许用于练习", "Use in practice")}</span></label>
        <div class="memory-detail-source">
          <span>${bi("来源", "Source")}</span>
          <strong>${esc(item.source_type === "conversation" ? bi("Pilo 对话", "Pilo conversation") : item.source_type === "practice" ? bi("练习结果", "Practice result") : bi("手动记录", "Manual record"))}</strong>
          <small>${esc(formatDate(item.created_at, true))} · ${Math.round(Number(item.confidence || 0) * 100)}%</small>
        </div>
        <div class="memory-detail-actions">
          <button class="is-primary" type="submit">${bi("保存记忆", "Save memory")}</button>
          <button type="button" data-memory-resolve>${bi("标记已解决", "Mark resolved")}</button>
          <button type="button" data-memory-delete>${bi("删除", "Delete")}</button>
        </div>
      </form>
      <section class="memory-change-history">
        <header><span>${bi("变更记录", "Change history")}</span><b>${changes.length}</b></header>
        ${changes.length ? changes.map((change) => `<div><i></i><span><strong>${esc(memoryChangeLabel(change.change_type))}</strong><small>${esc(formatDate(change.created_at, true))}</small></span><em>${esc(change.after?.title || change.before?.title || "")}</em></div>`).join("") : `<p>${bi("还没有变更记录。", "No changes yet.")}</p>`}
      </section>`;
    const form = node.querySelector("[data-memory-detail-form]");
    form?.addEventListener("submit", async (event) => {
      event.preventDefault();
      try {
        const data = await api(`/api/assistant/memory/${encodeURIComponent(item.id)}`, {
          method: "PATCH",
          body: {
            title: form.elements.title.value,
            content: form.elements.content.value,
            category: form.elements.category.value,
            status: form.elements.status.value,
            practice_scope: form.elements.practice_scope.checked,
          },
        });
        if (data.code === -1) throw new Error(data.error);
        await refreshMemorySurfaces();
        toast(bi("记忆已更新", "Memory updated"), "success");
      } catch (error) {
        toast(error.message, "error");
      }
    });
    node.querySelector("[data-memory-resolve]")?.addEventListener("click", async () => {
      try {
        const data = await api(`/api/assistant/memory/${encodeURIComponent(item.id)}`, {
          method: "PATCH",
          body: { status: "resolved" },
        });
        if (data.code === -1) throw new Error(data.error);
        await refreshMemorySurfaces();
        toast(bi("已标记为解决", "Marked resolved"), "success");
      } catch (error) {
        toast(error.message, "error");
      }
    });
    node.querySelector("[data-memory-delete]")?.addEventListener("click", async () => {
      if (!window.confirm(bi("删除这条记忆？", "Delete this memory?"))) return;
      try {
        const data = await api(`/api/assistant/memory/${encodeURIComponent(item.id)}`, { method: "DELETE" });
        if (data.code === -1) throw new Error(data.error);
        selectedMemoryId = "";
        await refreshMemorySurfaces();
        toast(bi("记忆已删除", "Memory deleted"), "success");
      } catch (error) {
        toast(error.message, "error");
      }
    });
  }

  async function refreshMemorySurfaces() {
    await Promise.all([
      loadAssistantStatus(),
      loadPersonalization(),
      loadAssistantHistory(),
      loadPracticeRecommendations(),
      loadMemoryLibrary(),
    ]);
  }

  async function sendAssistantMessage(message, scope = "today") {
    const text = String(message || "").trim();
    if (!text || assistantBusy) return;
    if (!currentUser) {
      openAuth("login");
      toast(bi("登录后才能使用个人记忆助手", "Sign in to use your personal memory companion"), "error");
      return;
    }
    assistantBusy = true;
    assistantMessages.push({ id: `local_${uid()}`, role: "user", content: text });
    renderAssistantLogs();
    $$("[data-assistant-input]").forEach((input) => {
      input.value = "";
      input.disabled = true;
    });
    $$("[data-assistant-form] button[type='submit']").forEach((button) => {
      button.disabled = true;
    });
    try {
      const project = piloProjectContext();
      const data = await api("/api/assistant/chat", {
        method: "POST",
        body: {
          message: text,
          lang: lang(),
          page: activeView,
          thread_id: assistantCurrentThread?.id || "",
          project_key: project.key,
          project_label: project.label,
          data_context: dataAnalysisSelection.length
            ? {
              analysis_id: dataAnalysisSelection.length === 1 ? dataAnalysisSelection[0].id : "",
              dataset_id: dataAnalysisSelection.length === 1
                ? dataAnalysisSelection[0].dataset_id || dataset?.dataset_id || ""
                : "",
              analysis_ids: dataAnalysisSelection.map((item) => item.id),
            }
            : {},
        },
      });
      if (data.code === -1) throw new Error(data.error);
      assistantMessages.push({
        id: data.message_id,
        role: "assistant",
        content: data.text,
        intent: data.intent,
        memories: data.memories || [],
        memory_ids: data.memory_ids || [],
        action: data.action || {},
        token_estimate: data.token_estimate || 0,
        created_at: data.created_at,
        thread_id: data.thread_id || assistantCurrentThread?.id || "",
      });
      if (data.thread) {
        assistantCurrentThread = data.thread;
        const index = assistantThreads.findIndex((thread) => thread.id === data.thread.id);
        if (index >= 0) assistantThreads[index] = data.thread;
        else assistantThreads.unshift(data.thread);
        try {
          localStorage.setItem("mindpile-active-thread", data.thread.id);
        } catch {}
      }
      assistantSavedTokens += Number(data.tokens_saved || 0);
      await Promise.all([
        loadAssistantStatus(),
        loadAssistantThreads(),
        loadPersonalization(),
        loadPracticeRecommendations(),
      ]);
      if (activeView === "memory") await loadMemoryLibrary();
      await loadProactiveInsights({ silent: true });
      renderAssistantLogs();
    } catch (error) {
      assistantMessages.push({
        id: `error_${uid()}`,
        role: "assistant",
        content: error.message,
      });
      renderAssistantLogs();
    } finally {
      assistantBusy = false;
      $$("[data-assistant-input]").forEach((input) => {
        input.disabled = false;
      });
      $$("[data-assistant-form] button[type='submit']").forEach((button) => {
        button.disabled = false;
      });
      const input = $(`[data-assistant-form="${scope}"] [data-assistant-input]`);
      input?.focus();
    }
  }

  async function rateAssistantMessage(buttonNode) {
    const messageId = buttonNode.dataset.assistantMessageId;
    const rating = buttonNode.dataset.assistantRating;
    const message = assistantMessages.find((item) => item.id === messageId);
    if (!message || message.feedback) return;
    try {
      const data = await api("/api/assistant/feedback", {
        method: "POST",
        body: { message_id: messageId, rating },
      });
      if (data.code === -1) throw new Error(data.error);
      message.feedback = rating;
      if (assistantStatus) {
        assistantStatus.helpful = Number(assistantStatus.helpful || 0) + (rating === "helpful" ? 1 : 0);
        assistantStatus.unhelpful = Number(assistantStatus.unhelpful || 0) + (rating === "unhelpful" ? 1 : 0);
      }
      await loadAssistantStatus();
      scheduleProactiveRefresh(400);
      renderAssistantLogs();
      renderAssistantMemoryPanel();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function executeAssistantAction(buttonNode) {
    const module = buttonNode.dataset.assistantAction;
    const query = buttonNode.dataset.assistantQuery || "";
    const track = buttonNode.dataset.assistantTrack || "";
    const mode = buttonNode.dataset.assistantMode || "";
    closeMemoryPet();
    if (!["practice", "research", "data", "plan"].includes(module)) return;
    if (module === "practice" && track) {
      practiceTrack = track;
      practiceMode = mode || practiceMode;
      renderTracks();
      updateRolePanel();
    }
    if (module === "research" && query) $("#researchQuestion").value = query;
    if (module === "data" && query) $("#dataQuestion").value = query;
    if (module === "plan") {
      $("#planFormPanel").hidden = false;
      setPlanCreateMode("system");
      if (query) $("#goalTitle").value = query;
    }
    setView(module);
  }

  const PET_POSITION_KEY = "cognitiveStudio.petPosition.v1";
  const PET_PANEL_SIZE_KEY = "cognitiveStudio.petPanelSize.v1";

  function clampPetPosition(left, top) {
    const button = $("#memoryPetButton");
    const width = button?.offsetWidth || 88;
    const height = button?.offsetHeight || 104;
    return {
      left: Math.max(8, Math.min(window.innerWidth - width - 8, left)),
      top: Math.max(8, Math.min(window.innerHeight - height - 8, top)),
    };
  }

  function applyPetPosition(left, top, persist = false) {
    const button = $("#memoryPetButton");
    if (!button) return;
    const position = clampPetPosition(left, top);
    button.style.left = `${position.left}px`;
    button.style.top = `${position.top}px`;
    button.style.right = "auto";
    button.style.bottom = "auto";
    if (persist) localStorage.setItem(PET_POSITION_KEY, JSON.stringify(position));
  }

  function restoreMemoryPetPosition() {
    try {
      const saved = JSON.parse(localStorage.getItem(PET_POSITION_KEY) || "null");
      if (saved && Number.isFinite(saved.left) && Number.isFinite(saved.top)) {
        applyPetPosition(saved.left, saved.top);
      }
    } catch {}
  }

  function bindMemoryPetDragging() {
    const button = $("#memoryPetButton");
    let drag = null;
    button.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      const rect = button.getBoundingClientRect();
      drag = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        left: rect.left,
        top: rect.top,
        moved: false,
      };
      button.setPointerCapture(event.pointerId);
    });
    button.addEventListener("pointermove", (event) => {
      if (!drag || event.pointerId !== drag.pointerId) return;
      const deltaX = event.clientX - drag.startX;
      const deltaY = event.clientY - drag.startY;
      if (Math.hypot(deltaX, deltaY) > 4) drag.moved = true;
      if (!drag.moved) return;
      applyPetPosition(drag.left + deltaX, drag.top + deltaY);
    });
    button.addEventListener("pointerup", (event) => {
      if (!drag || event.pointerId !== drag.pointerId) return;
      if (drag.moved) {
        const rect = button.getBoundingClientRect();
        applyPetPosition(rect.left, rect.top, true);
        petJustDragged = true;
        setTimeout(() => {
          petJustDragged = false;
        }, 0);
      }
      drag = null;
    });
    button.addEventListener("pointercancel", () => {
      drag = null;
    });
    window.addEventListener("resize", () => {
      const rect = button.getBoundingClientRect();
      if (button.style.left) applyPetPosition(rect.left, rect.top, true);
    });
    restoreMemoryPetPosition();
  }

  function clearPetPanelSize() {
    const panel = $(".memory-pet-panel");
    panel.classList.remove("has-custom-size");
    panel.style.width = "";
    panel.style.height = "";
  }

  function applySavedPetPanelSize() {
    if (window.innerWidth <= 620) return;
    try {
      const saved = JSON.parse(localStorage.getItem(PET_PANEL_SIZE_KEY) || "null");
      if (!saved || !Number.isFinite(saved.width) || !Number.isFinite(saved.height)) return;
      const panel = $(".memory-pet-panel");
      const width = Math.max(420, Math.min(window.innerWidth - 44, saved.width));
      const height = Math.max(440, Math.min(window.innerHeight - 44, saved.height));
      panel.style.width = `${width}px`;
      panel.style.height = `${height}px`;
      panel.classList.add("has-custom-size");
    } catch {}
  }

  function bindPetPanelResize() {
    const panel = $(".memory-pet-panel");
    const handle = $("#memoryPetResizeHandle");
    let resize = null;
    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || window.innerWidth <= 620) return;
      const rect = panel.getBoundingClientRect();
      resize = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        width: rect.width,
        height: rect.height,
      };
      panel.classList.remove("is-expanded");
      panel.classList.add("has-custom-size");
      handle.setPointerCapture(event.pointerId);
      event.preventDefault();
    });
    handle.addEventListener("pointermove", (event) => {
      if (!resize || event.pointerId !== resize.pointerId) return;
      const width = Math.max(420, Math.min(window.innerWidth - 44, resize.width + event.clientX - resize.startX));
      const height = Math.max(440, Math.min(window.innerHeight - 44, resize.height + event.clientY - resize.startY));
      panel.style.width = `${width}px`;
      panel.style.height = `${height}px`;
      localStorage.setItem(PET_PANEL_SIZE_KEY, JSON.stringify({ width, height }));
    });
    handle.addEventListener("pointerup", () => {
      resize = null;
    });
    handle.addEventListener("pointercancel", () => {
      resize = null;
    });
  }

  function toggleMemoryPetMaximize() {
    const panel = $(".memory-pet-panel");
    const button = $("#memoryPetMaximizeButton");
    const expanded = panel.classList.toggle("is-expanded");
    button.setAttribute("aria-pressed", expanded ? "true" : "false");
    button.setAttribute("aria-label", expanded ? bi("还原记忆助手大小", "Restore companion size") : bi("放大记忆助手", "Expand companion"));
    if (expanded) {
      panel.classList.remove("has-custom-size");
      panel.classList.remove("is-sidebar-collapsed");
      panel.style.width = "";
      panel.style.height = "";
    } else {
      panel.classList.remove("is-thread-open");
      applySavedPetPanelSize();
    }
    renderAssistantLogs();
    updatePiloSidebarState();
  }

  function openMemoryPet(expanded = false) {
    $("#memoryPetOverlay").hidden = false;
    const panel = $(".memory-pet-panel");
    if (!panel.classList.contains("has-custom-size")) applySavedPetPanelSize();
    if (expanded && !panel.classList.contains("is-expanded")) toggleMemoryPetMaximize();
    if (!expanded) panel.classList.remove("is-sidebar-collapsed");
    renderAssistantThreads();
    renderAssistantLogs();
    renderAssistantMemoryPanel();
    updatePiloSidebarState();
    setTimeout(() => $("#petAssistantInput").focus(), 80);
  }

  function closeMemoryPet() {
    $("#memoryPetOverlay").hidden = true;
  }

  function renderToday() {
    const date = new Date();
    $("#dateLabel").textContent = new Intl.DateTimeFormat(
      lang() === "en" ? "en-US" : "zh-CN",
      { month: "long", day: "numeric", weekday: "long" }
    ).format(date);
    const hour = date.getHours();
    $("#greetingLabel").textContent =
      hour < 11
        ? bi("早上好", "Good morning")
        : hour < 18
          ? bi("下午好", "Good afternoon")
          : bi("晚上好", "Good evening");
    renderCapabilityGraph();

    const task = pendingTask();
    const latest = state.events[0];
    if (personalMemory?.next_action) {
      $("#nextActionReason").textContent = `${personalId()} · ${bi("记忆推荐", "Memory pick")}`;
      $("#nextActionText").textContent = personalMemory.next_action.text;
      $("#nextActionButton").dataset.targetView = personalMemory.next_action.module;
      $("#nextActionButton").dataset.targetAction = personalMemory.next_action.module;
    } else if (task) {
      $("#nextActionReason").textContent = bi("来自当前计划", "From your plan");
      $("#nextActionText").textContent = task.title;
      $("#nextActionButton").dataset.targetView = "plan";
      $("#nextActionButton").dataset.targetAction = "plan";
    } else if (!latest) {
      $("#nextActionReason").textContent = bi("从一次真实演练开始", "Start with a real drill");
      $("#nextActionText").textContent = bi(
        "用 10 分钟完成一次实战陪练，系统会把结果变成可继续使用的复盘。",
        "Use ten minutes for a practice drill; the result becomes a reusable review."
      );
      $("#nextActionButton").dataset.targetView = "practice";
      $("#nextActionButton").dataset.targetAction = "practice";
    } else {
      $("#nextActionReason").textContent = bi("根据最近行为", "Based on recent activity");
      $("#nextActionText").textContent = bi(
        "把最近一次结果做成一份可编辑图表，或进入证据局检查一个关键判断。",
        "Turn the latest result into an editable chart, or test one key judgement in Evidence Court."
      );
      $("#nextActionButton").dataset.targetView = "data";
      $("#nextActionButton").dataset.targetAction = "data";
    }
    renderTodayNotes(task);

    const activePlan = state.plans
      .filter((plan) => (plan.tasks || []).some((item) => !item.done))
      .sort((a, b) => {
        if (Boolean(a.priority) !== Boolean(b.priority)) return a.priority ? -1 : 1;
        return new Date(a.due || 0) - new Date(b.due || 0);
      })[0];
    let contextDone = 0;
    let contextTotal = 3;
    if (activePlan) {
      $("#contextTitle").textContent = activePlan.title;
      const done = activePlan.tasks.filter((item) => item.done).length;
      contextDone = done;
      contextTotal = activePlan.tasks.length;
      $("#contextDescription").textContent = bi(
        `已完成 ${done}/${activePlan.tasks.length} 个推进步骤，最终产出：${activePlan.output || "未填写"}`,
        `${done}/${activePlan.tasks.length} steps complete. Deliverable: ${activePlan.output || "not set"}`
      );
    } else if (latest) {
      contextDone = 1;
      $("#contextTitle").textContent = latest.title;
      $("#contextDescription").textContent = latest.summary || formatDate(latest.createdAt, true);
    } else {
      $("#contextTitle").textContent = bi("还没有正在推进的任务", "No active work yet");
      $("#contextDescription").textContent = bi(
        "开始一次实战陪练，或在推进中建立目标，系统会保留上下文和下一步。",
        "Start practice or create a goal; the workspace will keep context and next steps."
      );
    }
    $("#contextState").textContent = `${contextDone} / ${contextTotal}`;
    $$("[data-context-step]").forEach((node, index) => {
      node.classList.toggle("is-done", index < contextDone);
    });

    $("#recentStrip").innerHTML =
      state.events.slice(0, 3).map((event) => `
        <button class="recent-item" type="button" data-open-module="${esc(event.module)}">
          <span class="recent-item__icon" aria-hidden="true">
            <svg><use href="#icon-${moduleIconName(event.module)}"></use></svg>
          </span>
          <span class="recent-item__copy">
            <strong>${esc(event.title)}</strong>
            <span>${formatDate(event.createdAt, true)}</span>
          </span>
          <span class="recent-item__signal" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
        </button>`).join("") ||
      `<div class="recent-item recent-item--empty">
        <span class="recent-item__icon" aria-hidden="true"><svg><use href="#icon-assets"></use></svg></span>
        <span class="recent-item__copy"><strong>${bi("暂无成果", "No outputs yet")}</strong><span>${bi("完成一次训练后生成", "Created after one session")}</span></span>
      </div>`;
    $$("[data-open-module]").forEach((button) => {
      button.addEventListener("click", () => setView(viewForModule(button.dataset.openModule)));
    });
    renderProactiveInsights();
  }

  const fallbackTracks = [
    { id: "interview", zh: "技术面试", en: "Technical interview", icon: "code", modes_zh: ["项目追问", "系统设计", "故障排查"], modes_en: ["Project", "System design", "Debugging"] },
    { id: "defense", zh: "学术答辩", en: "Academic defence", icon: "book", modes_zh: ["创新性", "方法", "贡献"], modes_en: ["Contribution", "Method", "Impact"] },
    { id: "workplace", zh: "职场沟通", en: "Workplace communication", icon: "handshake", modes_zh: ["汇报", "争取", "谈判", "危机"], modes_en: ["Update", "Request", "Negotiate", "Crisis"] },
    { id: "relationship", zh: "关系沟通", en: "Relationship communication", icon: "chat", modes_zh: ["表达", "倾听", "边界", "修复"], modes_en: ["Express", "Listen", "Boundary", "Repair"] },
  ];

  function tracks() {
    if (!platformMeta?.arena_tracks) return fallbackTracks;
    return Object.entries(platformMeta.arena_tracks).map(([id, item]) => {
      const fallback = fallbackTracks.find((entry) => entry.id === id) || fallbackTracks[0];
      return {
        id,
        zh: item.zh,
        en: item.en,
        description_zh: item.description_zh || "",
        description_en: item.description_en || "",
        modes_zh: item.modes_zh || fallback.modes_zh,
        modes_en: item.modes_en || fallback.modes_en,
        icon: fallback.icon,
      };
    });
  }

  function renderTracks() {
    const trackList = tracks();
    if (!trackList.some((track) => track.id === practiceTrack)) practiceTrack = trackList[0]?.id || "interview";
    if (selectedPracticeRecommendation?.track !== practiceTrack) {
      selectedPracticeRecommendation = practiceRecommendations.find(
        (item) => item.track === practiceTrack && item.personalized
      ) || null;
    }
    const trackCount = $("#practiceTrackCount");
    if (trackCount) trackCount.textContent = String(trackList.length);

    $("#practiceTracks").innerHTML = trackList.map((track, index) => {
      const isActive = track.id === practiceTrack;
      const modes = (lang() === "en" ? track.modes_en : track.modes_zh) || [];
      const recommendation = practiceRecommendations.find(
        (item) => item.track === track.id && item.personalized
      );
      return `
        <button class="practice-track ${isActive ? "is-active" : ""}" type="button" data-track="${track.id}" aria-pressed="${isActive ? "true" : "false"}" aria-label="${esc(track[lang()])}">
          <span class="practice-track__visual" data-track-visual="${track.id}" aria-hidden="true">
            <i></i><i></i><i></i><i></i><i></i>
          </span>
          <span class="practice-track__top">
            <span class="practice-track__icon"><svg><use href="#icon-${track.icon}"></use></svg></span>
            <span class="practice-track__state">${isActive ? `<i></i>${bi("已选择", "Selected")}` : String(index + 1).padStart(2, "0")}</span>
          </span>
          <span class="practice-track__copy">
            <strong>${esc(track[lang()])}</strong>
            <small>${modes.slice(0, 4).map((item) => esc(item)).join(" · ")}</small>
            ${recommendation ? `<em><i></i>${esc(recommendation.memory_excerpt || recommendation.reason || bi("与你近期经历相关", "Based on your recent memory"))}</em>` : ""}
          </span>
        </button>`;
    }).join("");

    const activeTrackIndex = trackList.findIndex((track) => track.id === practiceTrack);
    const activeIndex = $("#practiceActiveIndex");
    if (activeIndex) {
      activeIndex.textContent = `${String(Math.max(activeTrackIndex, 0) + 1).padStart(2, "0")} / ${String(trackList.length).padStart(2, "0")}`;
    }
    $$("[data-track]", $("#practiceTracks")).forEach((button) => {
      button.addEventListener("click", () => {
        practiceTrack = button.dataset.track;
        selectedPracticeRecommendation = practiceRecommendations.find(
          (item) => item.track === practiceTrack && item.personalized
        ) || null;
        renderTracks();
        renderPracticeMemoryContext();
        updateRolePanel();
      });
    });
    updateRolePanel();
    renderPracticeMemoryContext();
  }

  function renderPracticeRecommendations() {
    renderTracks();
    renderPracticeMemoryContext();
  }

  function renderPracticeMemoryContext() {
    const stack = $("#practiceMemoryStack");
    if (!stack) return;
    const matchingRecommendation = selectedPracticeRecommendation
      || practiceRecommendations.find((item) => item.track === practiceTrack && item.personalized);
    const chips = matchingRecommendation?.memory_excerpt
      ? [
        matchingRecommendation.memory_excerpt,
        matchingRecommendation.reason || "",
      ].filter(Boolean)
      : [];
    stack.innerHTML = chips.length
      ? Array.from(new Set(chips)).slice(0, 2).map((item) => `<span title="${esc(item)}">${esc(item)}</span>`).join("")
      : `<span class="is-empty">${currentUser ? bi("等待选取相关记忆", "Selecting relevant memory") : bi("登录后读取个人记忆", "Sign in to use personal memory")}</span>`;
    const actions = $("#practiceMemoryActions");
    if (actions) {
      actions.innerHTML = matchingRecommendation?.memory_id
        ? `<button type="button" data-practice-resolve-memory="${esc(matchingRecommendation.memory_id)}">${bi("已解决", "Resolved")}</button>`
        : "";
    }
  }

  async function loadPracticeRecommendations() {
    try {
      const data = await api(`/api/arena/recommendations?lang=${lang()}`);
      practiceRecommendations = Array.isArray(data.items) ? data.items : [];
    } catch {
      practiceRecommendations = tracks().filter((item) => item.id !== "interview").map((item) => ({
        id: `default:${item.id}`,
        track: item.id,
        track_name: item[lang()],
        mode: "focus",
        title: item.id === "defense" ? bi("回应研究边界", "Defend a research boundary") : item.id === "workplace" ? bi("准备一次工作对话", "Prepare a work conversation") : bi("把真实感受说清楚", "Name a real feeling"),
        summary: bi("从固定场景开始", "Start with a general scenario"),
        reason: bi("从固定场景开始", "Start with a general scenario"),
        memory_excerpt: "",
        personalized: false,
      }));
    }
    if (selectedPracticeRecommendation) {
      selectedPracticeRecommendation = practiceRecommendations.find(
        (item) => String(item.id) === String(selectedPracticeRecommendation.id)
      ) || null;
    }
    renderPracticeRecommendations();
  }

  function practiceParticlePoint(kind, index, total) {
    const lane = index / total;
    if (kind === 0) {
      if (lane < 0.54) {
        const angle = (lane / 0.54) * Math.PI * 2;
        return [-0.18 + Math.cos(angle) * 0.17, 0.25 + Math.sin(angle) * 0.115];
      }
      if (lane < 0.78) {
        const t = (lane - 0.54) / 0.24;
        return [-0.02 + t * 0.03, 0.20 - t * 0.92];
      }
      const t = (lane - 0.78) / 0.22;
      return [0.01 + Math.sin(t * Math.PI) * 0.20, -0.70 + t * 0.34];
    }
    if (kind === 1) {
      if (lane < 0.30) {
        const angle = (lane / 0.30) * Math.PI * 2;
        return [-0.31 + Math.cos(angle) * 0.15, 0.27 + Math.sin(angle) * 0.10];
      }
      if (lane < 0.56) {
        const angle = ((lane - 0.30) / 0.26) * Math.PI * 2;
        return [0.24 + Math.cos(angle) * 0.15, 0.14 + Math.sin(angle) * 0.10];
      }
      if (lane < 0.69) {
        const t = (lane - 0.56) / 0.13;
        return [-0.18 - t * 0.01, 0.22 - t * 0.94];
      }
      if (lane < 0.82) {
        const t = (lane - 0.69) / 0.13;
        return [0.38 - t * 0.01, 0.09 - t * 0.92];
      }
      const t = (lane - 0.82) / 0.18;
      return [-0.18 + t * 0.56, -0.72 - Math.sin(t * Math.PI) * 0.10];
    }
    if (lane < 0.30) {
      const angle = (lane / 0.30) * Math.PI * 2;
      return [-0.26 + Math.cos(angle) * 0.12, 0.28 + Math.sin(angle) * 0.08];
    }
    if (lane < 0.54) {
      const angle = ((lane - 0.30) / 0.24) * Math.PI * 2;
      return [0.08 + Math.cos(angle) * 0.12, 0.18 + Math.sin(angle) * 0.08];
    }
    if (lane < 0.72) {
      const t = (lane - 0.54) / 0.18;
      return [-0.14 + t * 0.04, 0.22 - t * 0.86];
    }
    const t = (lane - 0.72) / 0.28;
    return [0.15 + Math.sin(t * Math.PI * 2) * 0.13, -0.62 + t * 0.22];
  }

  function updatePracticeMotionButton() {
    const button = $("#practiceMotionToggle");
    if (!button) return;
    $("#practiceTracks")?.classList.toggle("is-motion-paused", practiceParticlePaused);
    button.setAttribute("aria-pressed", practiceParticlePaused ? "true" : "false");
    button.setAttribute("aria-label", practiceParticlePaused ? bi("继续场景动态效果", "Resume scene motion") : bi("暂停场景动态效果", "Pause scene motion"));
    button.title = button.getAttribute("aria-label");
    button.innerHTML = `<svg aria-hidden="true"><use href="#icon-${practiceParticlePaused ? "play" : "pause"}"></use></svg>`;
  }

  function startPracticeParticles() {
    const canvas = $("#practiceDailyParticles");
    if (!canvas) return;
    stopPracticeParticles();
    updatePracticeMotionButton();
    if (
      practiceParticlePaused ||
      document.hidden ||
      activeView !== "practice" ||
      $("#view-practice").hidden ||
      $("#practiceSetup").hidden ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    ) {
      return;
    }
    practiceParticleCanvas = canvas;
    practiceParticleContext = canvas.getContext("2d");
    if (!practiceParticleContext) return;
    const particles = Array.from({ length: 142 }, (_, index) => ({
      phase: index * 0.61,
      speed: 0.65 + (index % 9) * 0.045,
      size: index % 17 === 0 ? 2.8 : 1.15 + (index % 5) * 0.28,
      tone: index % 23 === 0 ? "lime" : index % 4 === 0 ? "light" : "dark",
    }));
    const render = (time) => {
      if (
        practiceParticlePaused ||
        document.hidden ||
        activeView !== "practice" ||
        !practiceParticleCanvas ||
        !practiceParticleCanvas.isConnected ||
        $("#practiceSetup").hidden
      ) {
        practiceParticleFrame = 0;
        return;
      }
      const rect = practiceParticleCanvas.getBoundingClientRect();
      if (!rect.width || !rect.height) {
        practiceParticleFrame = requestAnimationFrame(render);
        return;
      }
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const width = Math.round(rect.width * dpr);
      const height = Math.round(rect.height * dpr);
      if (practiceParticleCanvas.width !== width || practiceParticleCanvas.height !== height) {
        practiceParticleCanvas.width = width;
        practiceParticleCanvas.height = height;
      }
      const ctx = practiceParticleContext;
      ctx.clearRect(0, 0, width, height);
      const scale = Math.min(width * 0.53, height * 0.65);
      const cx = width * 0.51;
      const cy = height * 0.48;
      const cycle = (time % 9200) / 9200;
      const from = cycle < 0.5 ? 0 : 1;
      const to = cycle < 0.5 ? 1 : 2;
      const local = cycle < 0.5 ? cycle / 0.5 : (cycle - 0.5) / 0.5;
      const eased = local * local * (3 - 2 * local);
      particles.forEach((particle, index) => {
        const start = practiceParticlePoint(from, index, particles.length);
        const end = practiceParticlePoint(to, index, particles.length);
        const wobble = Math.sin(time * 0.00075 * particle.speed + particle.phase) * 2.4;
        const x = cx + (start[0] + (end[0] - start[0]) * eased) * scale + wobble;
        const y = cy + (start[1] + (end[1] - start[1]) * eased) * scale + Math.cos(time * 0.00062 + particle.phase) * 2;
        ctx.beginPath();
        ctx.arc(x, y, particle.size * dpr, 0, Math.PI * 2);
        ctx.fillStyle =
          particle.tone === "lime"
            ? "rgba(221,254,41,.92)"
            : particle.tone === "light"
              ? "rgba(255,255,255,.52)"
              : "rgba(0,0,0,.38)";
        ctx.fill();
      });
      practiceParticleFrame = requestAnimationFrame(render);
    };
    practiceParticleFrame = requestAnimationFrame(render);
  }

  function stopPracticeParticles() {
    if (practiceParticleFrame) {
      cancelAnimationFrame(practiceParticleFrame);
      practiceParticleFrame = 0;
    }
  }

  async function loadPlatform() {
    try {
      platformMeta = await api("/api/platform");
    } catch {
      platformMeta = null;
    }
    renderTracks();
    await loadPracticeRecommendations();
  }

  async function loadTechCatalog() {
    try {
      techCatalog = await api("/api/industry-job");
      const industries = Object.keys(techCatalog);
      const preferred =
        profileData().industry && industries.includes(profileData().industry)
          ? profileData().industry
          : industries[0];
      $("#practiceIndustry").innerHTML = industries
        .map((item) => `<option ${item === preferred ? "selected" : ""}>${esc(item)}</option>`)
        .join("");
      fillJobs();
    } catch {
      techCatalog = null;
    }
    updateRolePanel();
  }

  function fillJobs() {
    if (!techCatalog) return;
    const industry = $("#practiceIndustry").value;
    const jobs = techCatalog[industry] || [];
    const profession = profileData().profession;
    const preferred = jobs.includes(profession) ? profession : jobs[0] || "";
    $("#practiceJob").innerHTML = jobs
      .map((item) => `<option ${item === preferred ? "selected" : ""}>${esc(item)}</option>`)
      .join("");
  }

  function updateRolePanel() {
    const show = practiceTrack === "interview";
    $("#practiceRolePanel").hidden = !show;
  }

  function bindPractice() {
    $("#practiceIndustry").addEventListener("change", fillJobs);
    $("#practiceMemoryActions")?.addEventListener("click", async (event) => {
      const button = event.target.closest("[data-practice-resolve-memory]");
      if (!button) return;
      const memoryId = String(button.dataset.practiceResolveMemory || "").replace(/^record:/, "");
      if (!memoryId) return;
      try {
        const data = await api(`/api/assistant/memory/${encodeURIComponent(memoryId)}`, {
          method: "PATCH",
          body: { status: "resolved" },
        });
        if (data.code === -1) throw new Error(data.error);
        selectedPracticeRecommendation = null;
        await Promise.all([
          loadAssistantStatus(),
          loadPersonalization(),
          loadPracticeRecommendations(),
        ]);
        toast(bi("已标记为解决，不再优先推荐", "Marked resolved and removed from recommendations"), "success");
      } catch (error) {
        toast(error.message, "error");
      }
    });
    $("#practiceMotionToggle")?.addEventListener("click", () => {
      practiceParticlePaused = !practiceParticlePaused;
      if (practiceParticlePaused) stopPracticeParticles();
      else startPracticeParticles();
      updatePracticeMotionButton();
    });
    $("#practiceToolPanel").addEventListener("click", (event) => {
      const memoryButton = event.target.closest("[data-open-memory-library]");
      if (memoryButton) {
        setView("memory");
        return;
      }
      const insert = event.target.closest("[data-practice-insert]");
      if (!insert || $("#practiceAnswer").disabled) return;
      insert.classList.toggle("is-selected");
      insertPracticeText(insert.dataset.practiceInsert);
    });
    $("#practiceResponseTools").addEventListener("click", (event) => {
      const insert = event.target.closest("[data-practice-insert]");
      if (!insert || $("#practiceAnswer").disabled) return;
      insertPracticeText(insert.dataset.practiceInsert);
    });
    $$("#practiceMode button").forEach((button) => {
      button.addEventListener("click", () => {
        practiceMode = button.dataset.mode;
        $$("#practiceMode button").forEach((item) =>
          item.classList.toggle("is-active", item === button)
        );
      });
    });
    $("#startPracticeButton").addEventListener("click", startPractice);
    $("#submitPracticeButton").addEventListener("click", submitPractice);
    $("#practiceHintButton").addEventListener("click", requestPracticeHint);
    $("#readPracticeButton").addEventListener("click", () =>
      speakText($("#practiceQuestion").textContent)
    );
    $("#practiceVoiceButton").addEventListener("click", togglePracticeVoice);
    $("#nextPracticeButton").addEventListener("click", nextPracticeQuestion);
    $("#practiceFeedback").addEventListener("click", (event) => {
      const button = event.target.closest("#continueFollowButton");
      if (button) continuePracticeFollow(button);
    });
    $("#practiceBackButton").addEventListener("click", returnToPracticeSetup);
    $("#practiceSummaryBackButton").addEventListener("click", returnToPracticeSetup);
    $("#downloadPracticeReportButton").addEventListener("click", downloadPracticeReport);
    $("#restartPracticeButton").addEventListener("click", () => {
      resetPractice();
      setView("practice");
    });
    window.addEventListener("pagehide", () => discardPracticeRecording());
  }

  function bindMemoryLibrary() {
    let searchTimer = null;
    $("#memoryLibrarySearch")?.addEventListener("input", (event) => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        memoryLibraryQuery = event.target.value.trim();
        loadMemoryLibrary();
      }, 220);
    });
    $("#memoryCategoryFilters")?.addEventListener("click", (event) => {
      const button = event.target.closest("[data-memory-category]");
      if (!button) return;
      memoryLibraryCategory = button.dataset.memoryCategory || "";
      selectedMemoryId = "";
      loadMemoryLibrary();
    });
    $("#memoryStatusFilter")?.addEventListener("click", (event) => {
      const button = event.target.closest("[data-memory-status]");
      if (!button) return;
      memoryLibraryStatus = button.dataset.memoryStatus || "active";
      selectedMemoryId = "";
      loadMemoryLibrary();
    });
    $("#memoryDateFilter")?.addEventListener("change", (event) => {
      memoryLibraryDateRange = event.target.value || "30d";
      collapsedMemoryDates.clear();
      selectedMemoryId = "";
      renderMemoryLibrary();
    });
    $("#memoryViewSwitch")?.addEventListener("click", (event) => {
      const button = event.target.closest("[data-memory-view]");
      if (!button) return;
      memoryLibraryView = button.dataset.memoryView === "table" ? "table" : "list";
      renderMemoryLibrary();
    });
    $("#memoryTalkButton")?.addEventListener("click", () => {
      if (!currentUser) {
        openAuth("login");
        return;
      }
      openMemoryPet(true);
    });
  }

  async function startPractice() {
    const button = $("#startPracticeButton");
    discardPracticeRecording();
    setBusy(button, true);
    setStatus(bi("正在准备训练场景", "Preparing scenario"), "working");
    try {
      const job = practiceTrack === "interview" ? $("#practiceJob").value : "";
      const industry = practiceTrack === "interview" ? $("#practiceIndustry").value : "";
      const selectedMemoryIds = selectedPracticeRecommendation?.memory_id
        ? [selectedPracticeRecommendation.memory_id]
        : [];
      const data = await api("/api/arena/start", {
        method: "POST",
        body: {
          sid: uid(),
          track: practiceTrack,
          mode: practiceMode,
          lang: lang(),
          industry,
          job,
          memory_ids: selectedMemoryIds,
          scenario_seed: "",
        },
      });
      if (data.code === -1 || !data.question) {
        throw new Error(data.error || bi("训练场景没有生成，请先和 Pilo 补充背景。", "The scenario was not generated. Add context with Pilo first."));
      }
      await beginPracticeRecording();
      practice = {
        sid: data.sid,
        track: practiceTrack,
        question: data.question,
        evaluations: [],
        stage: "question",
        thesisFile: null,
        followHistory: [],
        followQuestion: "",
        followFocus: "",
        followDepth: 0,
        memoryRefs: data.question?.memory_refs || [],
        turns: [{ role: "assistant", content: data.question?.question || "" }],
      };
      $("#practiceSetup").hidden = true;
      $("#practiceSummary").hidden = true;
      $("#practiceSession").hidden = false;
      renderPracticeQuestion(data.question);
      const root = document.documentElement;
      const previousScrollBehavior = root.style.scrollBehavior;
      root.style.scrollBehavior = "auto";
      $("#practiceSession").focus({ preventScroll: true });
      window.scrollTo(0, 0);
      root.style.scrollBehavior = previousScrollBehavior;
      requestAnimationFrame(() => window.scrollTo(0, 0));
      setTimeout(() => window.scrollTo(0, 0), 160);
    } catch (error) {
      discardPracticeRecording();
      toast(error.message, "error");
      if (/Pilo|个人记忆|personal memory/i.test(error.message)) openMemoryPet(true);
    } finally {
      setBusy(button, false);
      setStatus(bi("准备就绪", "Ready"));
    }
  }

  function practiceFeedbackEmptyHtml() {
    return `<div class="practice-feedback-empty"><span><svg aria-hidden="true"><use href="#icon-lock"></use></svg></span><strong>${bi("提交后解锁分析", "Analysis unlocks after submission")}</strong></div>`;
  }

  function practiceScenarioMeta(track) {
    return {
      interview: {
        questionLabel: bi("面试官提问", "Interviewer"),
        context: bi("先给结论，再说明影响、取舍与验证。", "Lead with the conclusion, then explain impact, trade-offs, and validation."),
        placeholder: bi("输入回答，可点击系统节点补全。", "Type an answer or use a system node."),
        tools: [bi("先给结论", "Conclusion"), bi("补充证据", "Evidence"), bi("说明取舍", "Trade-off")],
      },
      defense: {
        questionLabel: bi("评委提问", "Committee"),
        context: bi("区分证据、推断和研究边界。", "Separate evidence, inference, and the study boundary."),
        placeholder: bi("回答评委问题，可引用论文材料。", "Answer the committee and cite your thesis."),
        tools: [bi("引用方法", "Method"), bi("引用结果", "Result"), bi("研究边界", "Boundary")],
      },
      workplace: {
        questionLabel: bi("对方角色", "Counterpart"),
        context: bi("先说事实和影响，再提出明确请求。", "State the facts and impact, then make a clear request."),
        placeholder: bi("写下你会怎样说。", "Write what you would say."),
        tools: [bi("事实", "Fact"), bi("影响", "Impact"), bi("请求", "Request")],
      },
      relationship: {
        questionLabel: bi("对方回应", "Their response"),
        context: bi("先讲自己的感受和需要，不替对方解释动机。", "Speak from your feeling and need without assigning a motive."),
        placeholder: bi("写下想说的话，或使用语音。", "Write a reply or use your voice."),
        tools: [bi("感受", "Feeling"), bi("需要", "Need"), bi("边界", "Boundary")],
      },
    }[track] || {
      questionLabel: bi("当前问题", "Current question"),
      context: bi("先用一句话说明你的主要判断。", "Start with your main judgement."),
      placeholder: bi("输入你的回答。", "Type your answer."),
      tools: [bi("先给结论", "Conclusion")],
    };
  }

  function practiceKnowledgeKind(question) {
    return /架构|系统|高并发|缓存|队列|分布式|微服务|数据库|接口|API|负载|一致性|可用性|扩容|降级/i.test(question)
      ? bi("架构图", "Architecture map")
      : bi("知识导图", "Knowledge map");
  }

  function practiceKnowledgeMapHtml(question) {
    const source = Array.isArray(question?.mindmap) ? question.mindmap : [];
    let branches = source
      .slice(0, 6)
      .map((branch) => ({
        name: String(branch?.name || branch?.label || "").trim(),
        children: (branch?.children || branch?.sub || [])
          .map((child) => String(child).trim())
          .filter(Boolean)
          .slice(0, 4),
      }))
      .filter((branch) => branch.name);
    if (!branches.length) {
      branches = (question?.keywords || [])
        .map((keyword) => String(keyword).trim())
        .filter(Boolean)
        .slice(0, 5)
        .map((name) => ({ name, children: [] }));
    }
    if (!branches.length) {
      branches = ["问题定义", "判断依据", "风险与取舍", "验证方式"].map((name) => ({ name, children: [] }));
    }

    const core = String(question?.keywords?.[0] || question?.track_name || bi("核心知识点", "Core concept"));
    const prompt = String(question?.question || "");
    const left = branches.filter((_, index) => index % 2 === 0);
    const right = branches.filter((_, index) => index % 2 === 1);
    const position = (side, items, index) => {
      const top = items.length === 1 ? 39 : 10 + (index / (items.length - 1)) * 72;
      return { side, top };
    };
    const nodes = [
      ...left.map((branch, index) => ({ ...branch, ...position("left", left, index) })),
      ...right.map((branch, index) => ({ ...branch, ...position("right", right, index) })),
    ];
    const connectorPaths = nodes.map((node) => {
      const y = Math.round((node.top / 100) * 400 + 32);
      return node.side === "left"
        ? `<path d="M300 200 C252 200 224 ${y} 190 ${y}"/>`
        : `<path d="M300 200 C348 200 376 ${y} 410 ${y}"/>`;
    }).join("");
    const focusText = String(practice?.followQuestion || prompt);
    return `
      <div class="practice-panel-head">
        <span><i class="practice-panel-icon"><svg><use href="#icon-layers"></use></svg></i>${practiceKnowledgeKind(prompt)}</span>
        <span>${branches.length} ${bi("个分支", "branches")}</span>
      </div>
      <div class="practice-knowledge-map" data-map-kind="${practiceKnowledgeKind(prompt)}">
        <svg class="practice-knowledge-links" viewBox="0 0 600 400" preserveAspectRatio="none" aria-hidden="true">
          <g>${connectorPaths}</g>
          ${nodes.map((node) => {
            const x = node.side === "left" ? 190 : 410;
            const y = Math.round((node.top / 100) * 400 + 32);
            return `<circle cx="${x}" cy="${y}" r="3.5"/>`;
          }).join("")}
        </svg>
        <div class="practice-knowledge-core">
          <span>${bi("核心知识点", "CORE CONCEPT")}</span>
          <strong>${esc(core)}</strong>
          <small>${esc(prompt.slice(0, 44))}${prompt.length > 44 ? "…" : ""}</small>
        </div>
        ${nodes.map((node) => {
          const tokens = [node.name, ...node.children].join("|");
          const active = [node.name, ...node.children].some((token) => token && focusText.includes(token));
          const insertText = [node.name, ...node.children].filter(Boolean).join("：");
          return `<button class="practice-knowledge-node ${active ? "is-focus" : ""}" type="button" style="--node-top:${node.top}%;--node-side:${node.side}" data-practice-insert="${esc(insertText)}" data-knowledge-tokens="${esc(tokens)}" aria-label="${esc(node.name)}">
            <span><i></i>${esc(node.name)}</span>
            ${node.children.length ? `<small>${esc(node.children.join(" · "))}</small>` : ""}
          </button>`;
        }).join("")}
      </div>`;
  }

  function refreshPracticeKnowledgeFocus(questionText) {
    $$(".practice-knowledge-node").forEach((node) => {
      const tokens = String(node.dataset.knowledgeTokens || "").split("|").filter(Boolean);
      node.classList.toggle("is-focus", tokens.some((token) => questionText.includes(token)));
    });
  }

  function practiceContextData(track) {
    const question = practice?.question || {};
    const memory = practice?.memoryRefs?.[0] || question.memory_refs?.[0] || null;
    const fallback = {
      workplace: {
        counterpart: bi("负责人", "Decision maker"),
        goal: bi("说明事实、影响和明确请求", "Explain the facts, impact, and request"),
        criteria: [bi("事实", "Facts"), bi("请求", "Request"), bi("下一步", "Next step")],
      },
      relationship: {
        counterpart: bi("对话对象", "The other person"),
        goal: bi("表达感受、需要和边界", "Express feeling, need, and boundary"),
        criteria: [bi("感受", "Feeling"), bi("需要", "Need"), bi("边界", "Boundary")],
      },
    }[track] || {
      counterpart: bi("对话对象", "Counterpart"),
      goal: bi("完成一轮真实对话", "Complete a real conversation"),
      criteria: [],
    };
    const criteria = Array.isArray(question.success_criteria)
      ? question.success_criteria
      : fallback.criteria;
    return {
      memory,
      counterpart: question.counterpart || fallback.counterpart,
      goal: question.goal || fallback.goal,
      constraints: question.constraints || "",
      reason: question.training_reason || "",
      criteria: criteria.map((item) => String(item)).filter(Boolean),
    };
  }

  function practiceContextInspectorHtml(track) {
    const context = practiceContextData(track);
    const turns = (practice?.turns || []).slice(-4);
    return `
      <div class="practice-panel-head">
        <span><i class="practice-panel-icon"><svg><use href="#icon-${track === "relationship" ? "chat" : "handshake"}"></use></svg></i>${bi("情境检查器", "Context inspector")}</span>
        <span>${esc(context.counterpart)}</span>
      </div>
      <div class="practice-context-brief">
        <span>${bi("这次要完成", "Goal")}</span>
        <strong>${esc(context.goal)}</strong>
        <small>${esc(context.constraints || context.reason || bi("依据当前记忆生成", "Generated from current memory"))}</small>
      </div>
      <div class="practice-context-rows">
        <div>
          <span>${bi("对话对象", "Counterpart")}</span>
          <strong>${esc(context.counterpart)}</strong>
        </div>
        <div>
          <span>${bi("记忆依据", "Memory")}</span>
          <strong>${esc(context.memory?.title || bi("暂无匹配记忆", "No matching memory"))}</strong>
          ${context.memory?.content ? `<small>${esc(String(context.memory.content).slice(0, 74))}</small>` : `<button type="button" data-open-memory-library>${bi("补充背景", "Add context")}</button>`}
        </div>
        <div>
          <span>${bi("推荐原因", "Why now")}</span>
          <strong>${esc(context.reason || bi("与当前场景相关", "Relevant to this scenario"))}</strong>
        </div>
      </div>
      <div class="practice-context-signals">
        ${context.criteria.slice(0, 4).map((item) => `<button type="button" data-practice-insert="${esc(item)}">${esc(item)}</button>`).join("")}
      </div>
      <div class="practice-live-trail">
        <header><span>${bi("本轮轨迹", "This session")}</span><b>${turns.length}</b></header>
        ${turns.map((turn) => `<div class="${turn.role === "user" ? "is-user" : ""}"><i>${turn.role === "user" ? bi("你", "You") : "Pilo"}</i><span>${esc(String(turn.content || "").slice(0, 92))}</span></div>`).join("") || `<p>${bi("对话从这里开始。", "The conversation starts here.")}</p>`}
      </div>`;
  }

  function practiceToolPanelHtml(track) {
    if (track === "interview") {
      return practiceKnowledgeMapHtml(practice?.question);
    }
    if (track === "defense") {
      return `
        <div class="practice-panel-head"><span><i class="practice-panel-icon"><svg><use href="#icon-book"></use></svg></i>${bi("论文材料", "Thesis material")}</span><span id="practiceThesisStatus">${bi("未上传", "No file")}</span></div>
        <div class="practice-memory-brief">
          <span>${bi("本次依据", "Memory context")}</span>
          <strong>${esc(practice?.memoryRefs?.[0]?.title || practice?.question?.reference || bi("研究记忆", "Research memory"))}</strong>
          <small>${esc(String(practice?.memoryRefs?.[0]?.content || practice?.question?.training_reason || "").slice(0, 88))}</small>
        </div>
        <div class="practice-upload-card">
          <input id="practiceThesisFile" type="file" accept=".pdf,.doc,.docx,.txt,.md" hidden>
          <label for="practiceThesisFile"><span><svg><use href="#icon-upload"></use></svg></span><strong>${bi("上传论文材料", "Upload thesis")}</strong><small>PDF · DOCX · MD</small></label>
          <div class="practice-file-preview" id="practiceThesisFilePreview"><span>PDF</span><div><strong>${bi("等待上传", "Waiting for file")}</strong><small>${bi("上传后可建立引用", "Add citations after upload")}</small></div></div>
        </div>
        <div class="practice-citation-map">
          <svg viewBox="0 0 420 220" preserveAspectRatio="none" aria-hidden="true"><g fill="none" stroke="rgba(0,0,0,.13)"><path d="M86 46C150 46 157 55 216 55S313 55 338 55M239 58V150M87 180L220 122M339 138L316 180"/></g></svg>
          <button type="button" data-practice-insert="研究问题">${bi("研究问题", "Problem")}</button>
          <button type="button" data-practice-insert="方法">${bi("方法", "Method")}</button>
          <button type="button" data-practice-insert="实验">${bi("实验", "Study")}</button>
          <button type="button" data-practice-insert="结论">${bi("结论", "Conclusion")}</button>
          <button type="button" class="is-key" data-practice-insert="创新点">${bi("创新点", "Contribution")}</button>
        </div>`;
    }
    if (track === "workplace") {
      return practiceContextInspectorHtml(track);
    }
    return practiceContextInspectorHtml(track);
  }

  function renderPracticeWorkspace() {
    const track = practice?.track || practiceTrack;
    const meta = practiceScenarioMeta(track);
    const session = $("#practiceSession");
    session.dataset.practiceLayout = track;
    const questionCard = $("#practiceQuestionCard");
    const toolPanel = $("#practiceToolPanel");
    questionCard.classList.toggle("is-blue", ["interview", "workplace"].includes(track));
    toolPanel.classList.toggle("is-blue", ["defense", "relationship"].includes(track));
    $("#practiceQuestionLabel").textContent = meta.questionLabel;
    $("#practiceAnswer").placeholder = meta.placeholder;
    $("#practiceResponseTools").innerHTML = meta.tools
      .map((label) => `<button type="button" data-practice-insert="${esc(label)}">${esc(label)}</button>`)
      .join("");
    toolPanel.innerHTML = practiceToolPanelHtml(track);
    refreshPracticeKnowledgeFocus(`${practice.followQuestion || ""} ${practice.followFocus || ""} ${practice.question?.question || ""}`);

    const paintThesisFile = (file) => {
      if (!file) return;
      $("#practiceThesisStatus").textContent = bi("已关联", "Linked");
      $("#practiceThesisFilePreview").innerHTML = `<span>${esc(file.name.split(".").pop()?.toUpperCase() || "FILE")}</span><div><strong>${esc(file.name)}</strong><small>${Math.max(1, Math.round(file.size / 1024))} KB</small></div>`;
    };

    paintThesisFile(practice?.thesisFile);
    const fileInput = $("#practiceThesisFile");
    fileInput?.addEventListener("change", () => {
      const file = fileInput.files?.[0];
      if (!file) return;
      practice.thesisFile = { name: file.name, size: file.size, type: file.type };
      paintThesisFile(practice.thesisFile);
      setStatus(bi("论文材料已关联", "Thesis material linked"), "saved");
    });
  }

  function addPracticeTurn(role, content) {
    if (!practice || !content) return;
    const turns = practice.turns || [];
    if (turns.at(-1)?.role === role && turns.at(-1)?.content === content) return;
    practice.turns = [...turns, { role, content }];
    if (activeView === "practice" && !$("#practiceSession").hidden) {
      renderPracticeWorkspace();
    }
  }

  function insertPracticeText(text) {
    const answer = $("#practiceAnswer");
    if (!answer) return;
    const separator = answer.value.trim() ? (lang() === "en" ? " · " : "，") : "";
    answer.value += `${separator}${text}`;
    answer.focus();
    answer.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function resetPractice() {
    if (practiceListening) stopPracticeVoice(true);
    clearInterval(practiceTimer);
    discardPracticeRecording();
    practice = null;
    $("#practiceSession").hidden = true;
    $("#practiceSummary").hidden = true;
    $("#practiceSetup").hidden = false;
    $("#practiceFeedback").innerHTML = practiceFeedbackEmptyHtml();
    $("#practiceSummaryDetails").innerHTML = "";
    $("#practiceRecordingPanel").hidden = true;
  }

  function renderPracticeSessionMemory(question) {
    const refs = Array.isArray(question?.memory_refs) ? question.memory_refs : [];
    practice.memoryRefs = refs;
    const node = $("#practiceSessionMemory");
    if (!node) return;
    node.hidden = refs.length === 0;
    node.innerHTML = refs.slice(0, 3).map((item) => `
      <span title="${esc(item.content || "")}">
        <i></i>${esc(item.title || bi("个人记忆", "Personal memory"))}
      </span>
    `).join("");
  }

  function returnToPracticeSetup() {
    window.speechSynthesis?.cancel();
    resetPractice();
    setView("practice");
    setStatus(bi("已返回训练场景", "Back to scenarios"), "saved");
    requestAnimationFrame(() => {
      $(".practice-track.is-active")?.focus({ preventScroll: true });
    });
  }

  function renderPracticeQuestion(question) {
    practice.question = question;
    practice.stage = "question";
    practice.followHistory = [];
    practice.followQuestion = "";
    practice.followFocus = "";
    practice.followDepth = 0;
    renderPracticeWorkspace();
    addPracticeTurn("assistant", question.question || "");
    $("#practiceProgress").textContent = `${question.progress} / ${question.total}`;
    $("#practiceTrackName").textContent = question.track_name;
    $("#practiceQuestionLabel").textContent = practiceScenarioMeta(practice.track).questionLabel;
    $("#practiceQuestion").textContent = question.question;
    $("#practiceContext").textContent = question.context || practiceScenarioMeta(practice.track).context;
    renderPracticeSessionMemory(question);
    $("#practiceHints").innerHTML = "";
    $("#practiceAnswer").value = "";
    $("#practiceAnswer").disabled = false;
    $("#submitPracticeButton").hidden = false;
    $("#submitPracticeButton").disabled = false;
    $("#practiceHintButton").disabled = false;
    $("#nextPracticeButton").hidden = true;
    $("#practiceFeedback").classList.remove("has-result");
    $("#practiceFeedback").innerHTML = practiceFeedbackEmptyHtml();
    practiceStartedAt = Date.now();
    clearInterval(practiceTimer);
    practiceTimer = setInterval(() => {
      const seconds = Math.floor((Date.now() - practiceStartedAt) / 1000);
      $("#practiceTimer").textContent = `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
    }, 1000);
    speakText(question.question);
  }

  async function requestPracticeHint() {
    if (!practice) return;
    const button = $("#practiceHintButton");
    setBusy(button, true);
    try {
      const data = await api("/api/arena/hint", { method: "POST", body: { sid: practice.sid } });
      if (data.code === -1) throw new Error(data.error);
      const node = document.createElement("div");
      node.className = "hint-card";
      node.textContent = `${bi("线索", "Cue")} ${data.level} · ${data.hint}`;
      $("#practiceHints").appendChild(node);
      if (data.level >= 3) button.disabled = true;
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  async function submitPractice() {
    if (!practice) return;
    const text = $("#practiceAnswer").value.trim();
    const wasFollow = practice.stage === "follow";
    if (!text) {
      toast(bi("请先作答", "Answer first"), "error");
      return;
    }
    if (
      practice.stage !== "follow" &&
      /想不起来|不知道|卡壳|空白|don't know|stuck|blank/i.test(text) &&
      text.length < 30
    ) {
      await requestPracticeHint();
      return;
    }
    if (practiceListening) stopPracticeVoice(true);
    const button = $("#submitPracticeButton");
    setBusy(button, true);
    setStatus(bi("正在分析回答", "Analyzing answer"), "working");
    try {
      const result =
        practice.stage === "follow"
          ? await api("/api/arena/follow", {
              method: "POST",
              body: { sid: practice.sid, answer: text },
            })
          : await api("/api/arena/answer", {
              method: "POST",
              body: { sid: practice.sid, answer: text },
            });
      if (result.code === -1) throw new Error(result.error);
      if (!practice) return;
      addPracticeTurn("user", text);
      if (result.type === "follow") {
        showPracticeFollow(result);
      } else {
        if (wasFollow) {
          practice.followHistory.push({
            question: practice.followQuestion,
            answer: text,
            depth: practice.followDepth,
            evaluation: result.evaluation,
          });
        }
        renderPracticeEvaluation(result.evaluation, result.has_next, result);
      }
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
      setStatus(bi("回答已保存", "Answer saved"), "saved");
      resetStatusLater();
    }
  }

  function showPracticeFollow(data) {
    if (!practice) return;
    practice.stage = "follow";
    practice.followQuestion = String(data.follow_question || "");
    practice.followFocus = String(data.focus || "");
    practice.followDepth = Number(data.depth || practice.followDepth + 1 || 1);
    $("#practiceQuestionLabel").textContent = bi(
      `追问 ${practice.followDepth} / ${data.max_depth || 5}`,
      `Follow-up ${practice.followDepth} / ${data.max_depth || 5}`
    );
    $("#practiceQuestion").textContent = practice.followQuestion;
    $("#practiceContext").textContent = data.focus
      ? bi(`继续验证：${data.focus}`, `Verify further: ${data.focus}`)
      : bi("继续说明证据、取舍与验证方式。", "Explain the evidence, trade-off, and verification.");
    $("#practiceAnswer").value = "";
    $("#practiceAnswer").disabled = false;
    $("#practiceAnswer").focus();
    $("#submitPracticeButton").hidden = false;
    $("#submitPracticeButton").disabled = false;
    $("#practiceHintButton").disabled = false;
    $("#nextPracticeButton").hidden = true;
    $("#practiceFeedback").classList.remove("has-result");
    $("#practiceFeedback").innerHTML = `
      <div class="practice-follow-wait">
        <span><svg aria-hidden="true"><use href="#icon-spark"></use></svg></span>
        <div><strong>${bi(`第 ${practice.followDepth} 轮追问`, `Follow-up ${practice.followDepth}`)}</strong><small>${bi("回答后更新本轮判断", "Submit to update the assessment")}</small></div>
      </div>`;
    addPracticeTurn("assistant", practice.followQuestion);
    refreshPracticeKnowledgeFocus(`${practice.followQuestion} ${practice.followFocus}`);
    speakText(practice.followQuestion);
    $("#practiceQuestionCard").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function continuePracticeFollow(button) {
    if (!practice) return;
    if (practice.stage === "follow") {
      toast(bi("先完成当前追问", "Finish the current follow-up first"), "error");
      return;
    }
    setBusy(button, true);
    try {
      const data = await api("/api/arena/probe", {
        method: "POST",
        body: { sid: practice.sid },
      });
      if (data.code === -1) throw new Error(data.error);
      showPracticeFollow(data);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function practiceDimensionLabels(track) {
    return {
      interview: {
        logic: bi("逻辑", "Logic"),
        pressure: bi("抗压", "Pressure"),
        accuracy: bi("准确", "Accuracy"),
        adaptability: bi("应变", "Adaptability"),
        mainline: bi("主线", "Mainline"),
      },
      defense: {
        logic: bi("论证", "Argument"),
        pressure: bi("质疑稳定", "Composure"),
        accuracy: bi("证据", "Evidence"),
        adaptability: bi("边界调整", "Boundary"),
        mainline: bi("研究主线", "Research line"),
      },
      workplace: {
        logic: bi("结论", "Conclusion"),
        pressure: bi("压力稳定", "Composure"),
        accuracy: bi("事实", "Facts"),
        adaptability: bi("备选方案", "Fallback"),
        mainline: bi("决策请求", "Decision"),
      },
      relationship: {
        logic: bi("表达", "Clarity"),
        pressure: bi("情绪稳定", "Regulation"),
        accuracy: bi("事实", "Facts"),
        adaptability: bi("回应空间", "Respect"),
        mainline: bi("需要边界", "Need"),
      },
    }[track] || {
      logic: bi("逻辑", "Logic"),
      pressure: bi("抗压", "Pressure"),
      accuracy: bi("准确", "Accuracy"),
      adaptability: bi("应变", "Adaptability"),
      mainline: bi("主线", "Mainline"),
    };
  }

  function renderPracticeEvaluation(evaluation, hasNext, envelope) {
    if (!practice) return;
    clearInterval(practiceTimer);
    practice.evaluations.push(evaluation);
    practice.stage = "evaluated";
    $("#practiceAnswer").disabled = true;
    $("#submitPracticeButton").hidden = true;
    $("#practiceHintButton").disabled = true;
    $("#nextPracticeButton").hidden = false;
    $("#nextPracticeButton").textContent = hasNext
      ? bi("下一题", "Next question")
      : bi("完成并查看画像", "Finish and view profile");
    const dims = evaluation.dimensions || {};
    const labels = practiceDimensionLabels(practice.track);
    const dimensionValues = Object.keys(labels).map((key) => Number(dims[key] || 0));
    const lowest = Math.min(...dimensionValues);
    const highest = Math.max(...dimensionValues);
    const followCount = practice.followHistory.length;
    const scoreTier = evaluation.score >= 80 ? "strong" : evaluation.score >= 60 ? "steady" : "focus";
    const hits = Array.isArray(evaluation.hits) ? [...new Set(evaluation.hits)].slice(0, 4) : [];
    const blindspots = Array.isArray(evaluation.blindspots) ? [...new Set(evaluation.blindspots)].slice(0, 4) : [];
    $("#practiceFeedback").innerHTML = `
      <div class="practice-review" data-score-tier="${scoreTier}">
        <section class="practice-review-score">
          <div class="practice-score-ring" style="--score-angle:${Number(evaluation.score || 0) * 3.6}deg">
            <strong>${esc(evaluation.score)}</strong><span>/ 100</span>
          </div>
          <div class="practice-review-score-copy">
            <span>${followCount ? bi(`追问 ${followCount} 轮后`, `After ${followCount} follow-ups`) : bi("本轮表现", "Round result")}</span>
            <strong>${scoreTier === "strong" ? bi("表现稳定", "Strong") : scoreTier === "steady" ? bi("主线清楚", "Steady") : bi("需要收拢", "Needs focus")}</strong>
            <p>${esc(evaluation.comment)}</p>
          </div>
        </section>
        <div class="practice-review-main">
          <div class="practice-dimension-grid">
            ${Object.entries(labels).map(([key, label]) => {
              const value = Number(dims[key] || 0);
              const state = value === highest ? "is-best" : value === lowest ? "is-weak" : "";
              return `<div class="practice-dimension-card ${state}" style="--dimension:${value}%"><span>${label}</span><strong>${value}</strong><i></i></div>`;
            }).join("")}
          </div>
          <div class="practice-review-chips">
            <div class="practice-review-chip-group">
              <span>${bi("已命中", "Covered")}</span>
              <div>${(hits.length ? hits : [bi("整体方向", "General direction")]).map((item) => `<b class="is-hit">${esc(item)}</b>`).join("")}</div>
            </div>
            <div class="practice-review-chip-group">
              <span>${bi("优先补齐", "Next focus")}</span>
              <div>${(blindspots.length ? blindspots : [bi("补充验证结果", "Add verification")]).map((item) => `<b class="is-gap">${esc(item)}</b>`).join("")}</div>
            </div>
          </div>
          <div class="practice-review-foot">
            ${envelope.reference ? `<details class="practice-reference"><summary>${bi("参考要点", "Reference")}</summary><p>${esc(envelope.reference)}</p></details>` : "<span></span>"}
            ${practice.followHistory.length ? `<details class="practice-follow-history"><summary>${bi(`追问轨迹 ${practice.followHistory.length}`, `${practice.followHistory.length} follow-ups`)}</summary>${practice.followHistory.map((item) => `<div><b>${esc(item.question)}</b><span>${esc(item.answer)}</span><em>${esc(item.evaluation.score)}</em></div>`).join("")}</details>` : ""}
            ${envelope.can_follow_more ? `<button class="practice-review-follow" id="continueFollowButton" type="button"><svg aria-hidden="true"><use href="#icon-spark"></use></svg><span>${bi(`继续追问 ${Math.min(Number(envelope.follow_depth || 0) + 1, Number(envelope.max_depth || 5))} / ${Number(envelope.max_depth || 5)}`, `Follow up ${Math.min(Number(envelope.follow_depth || 0) + 1, Number(envelope.max_depth || 5))} / ${Number(envelope.max_depth || 5)}`)}</span></button>` : ""}
          </div>
        </div>
      </div>`;
    $("#practiceFeedback").classList.add("has-result");
    addEvent(
      "practice",
      "practice_round",
      {
        score: evaluation.score,
        dimensions: dims,
        blindspots: evaluation.blindspots || [],
        track: practiceTrack,
        track_name: TRACK_LABELS[practiceTrack]?.[lang()] || practiceTrack,
        question: $("#practiceQuestion").textContent,
        summary: bi(`得分 ${evaluation.score}`, `Score ${evaluation.score}`),
      },
      bi("实战陪练", "Practice round"),
      evaluation.comment
    );
    speakText(evaluation.comment);
    if (evaluation.score >= 80) celebrate(70);
  }

  async function nextPracticeQuestion() {
    if (!practice) return;
    const button = $("#nextPracticeButton");
    setBusy(button, true);
    try {
      const data = await api("/api/arena/next", {
        method: "POST",
        body: { sid: practice.sid },
      });
      if (data.code === -1) throw new Error(data.error);
      if (data.done) finishPracticeSummary(data.summary, data.answers || []);
      else renderPracticeQuestion(data.question);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function finishPracticeSummary(summary, answers = []) {
    clearInterval(practiceTimer);
    $("#practiceSession").hidden = true;
    $("#practiceSummary").hidden = false;
    $("#practiceToAssets")?.remove();
    practice.summary = summary;
    practice.answers = Array.isArray(answers) ? answers : [];
    practice.stage = "summary";
    finalizePracticeRecording();
    const labelMap = practiceDimensionLabels(practice.track);
    const labels = ["logic", "pressure", "accuracy", "adaptability", "mainline"].map((key) => labelMap[key]);
    const values = Object.values(summary).map((value) => Number(value) || 0);
    renderRadar("practiceRadar", labels, values);
    const average = Math.round(values.reduce((sum, value) => sum + value, 0) / Math.max(values.length, 1));
    const dimensionKeys = ["logic", "pressure", "accuracy", "adaptability", "mainline"];
    const ranked = dimensionKeys
      .map((key, index) => ({ key, label: labels[index], value: Number(summary[key] || 0) }))
      .sort((left, right) => right.value - left.value);
    const groups = groupPracticeAnswers(practice.answers);
    const followCount = practice.answers.filter((item) => item.is_follow).length;
    const covered = uniquePracticeItems(
      practice.answers.flatMap((item) => item.evaluation?.hits || [])
    ).slice(0, 8);
    const gaps = uniquePracticeItems(
      practice.answers.flatMap((item) => item.evaluation?.blindspots || [])
    ).slice(0, 8);
    const level =
      average >= 82 ? bi("整体表现稳定", "Strong overall") :
      average >= 65 ? bi("主线已经成形", "Clear mainline") :
      bi("优先补齐证据", "Build the evidence");
    $("#practiceSummaryCopy").innerHTML = `
      <div class="practice-summary-scorecard">
        <div>
          <span>${bi("本轮综合得分", "SESSION SCORE")}</span>
          <strong>${average}<small>/100</small></strong>
        </div>
        <div class="practice-summary-verdict">
          <span>${esc(level)}</span>
          <p>${bi(
            `优势在${ranked[0].label}，下一步优先提升${ranked[ranked.length - 1].label}。`,
            `Strongest in ${ranked[0].label}; prioritize ${ranked[ranked.length - 1].label} next.`
          )}</p>
        </div>
      </div>
      <div class="practice-summary-facts">
        <span><b>${groups.length}</b>${bi(" 道主题", " main questions")}</span>
        <span><b>${followCount}</b>${bi(" 轮追问", " follow-ups")}</span>
        <span><b>${covered.length}</b>${bi(" 个命中点", " covered points")}</span>
        <span><b>${gaps.length}</b>${bi(" 个待补点", " knowledge gaps")}</span>
      </div>
      <div class="practice-summary-note">
        <span>${bi("结果说明", "Note")}</span>
        <p>${bi("本报告描述本轮训练表现，用于定位下一次练习，不代表固定人格或能力上限。", "This report describes this session and guides the next practice; it is not a fixed ability limit.")}</p>
      </div>
      <button class="practice-summary-assets" type="button" id="practiceToAssets">
        <svg aria-hidden="true"><use href="#icon-assets"></use></svg>
        <span>${bi("去成果库查看", "Open asset library")}</span>
        <svg aria-hidden="true"><use href="#icon-arrow"></use></svg>
      </button>`;
    $("#practiceToAssets").addEventListener("click", () => setView("assets"));
    renderPracticeSummaryDetails(groups, summary);
    $("#downloadPracticeReportButton").disabled = false;
    addEvent(
      "practice",
      "practice_complete",
      { score: average, dimensions: summary, summary: bi(`平均 ${average} 分`, `Average ${average}`) },
      bi("完成实战陪练", "Practice complete"),
      bi("已写入个人表现趋势", "Added to personal performance")
    );
    if (average >= 75) celebrate(90);
  }

  function groupPracticeAnswers(answers) {
    const groups = [];
    let current = null;
    answers.forEach((item) => {
      if (!item || typeof item !== "object") return;
      if (!item.is_follow) {
        current = { main: item, follows: [] };
        groups.push(current);
      } else if (current) {
        current.follows.push(item);
      }
    });
    return groups;
  }

  function uniquePracticeItems(items) {
    const seen = new Set();
    return items
      .map((item) => String(item || "").trim())
      .filter((item) => {
        if (!item || seen.has(item)) return false;
        seen.add(item);
        return true;
      });
  }

  function practiceKnowledgeTokens(item) {
    const knowledge = item?.knowledge || {};
    const direct = Array.isArray(knowledge.keywords) ? knowledge.keywords : [];
    const mindmap = Array.isArray(knowledge.mindmap)
      ? knowledge.mindmap.flatMap((branch) => [
          branch?.name || branch?.label || "",
          ...(Array.isArray(branch?.children) ? branch.children : []),
        ])
      : [];
    return uniquePracticeItems([...direct, ...mindmap]).slice(0, 8);
  }

  function practiceWeakActions(summary, gaps) {
    const actionMap = {
      logic: bi("用“结论 - 依据 - 取舍 - 验证”重答最低分题目，并把每一步压缩成一句话。", "Answer the lowest-scoring question again with a conclusion, evidence, trade-off, and verification."),
      pressure: bi("开启压力追问，只保留 20 秒准备时间，练习在被追问时先稳住主线。", "Use pressure mode and allow 20 seconds of preparation before holding the mainline under follow-ups."),
      accuracy: bi("先复习本轮盲点，再不看参考答案复述概念边界和适用条件。", "Review this session's gaps, then restate each concept's boundary without looking at the reference."),
      adaptability: bi("为最低分题目补充一个失败场景，说明触发条件、降级动作和验证指标。", "Add one failure scenario to the weakest answer, including triggers, fallback action, and validation."),
      mainline: bi("把每个回答压缩为一句主张，再补三项证据，避免背景信息盖过结论。", "Compress each answer into one claim, then add three pieces of evidence."),
    };
    const weakest = Object.entries(summary || {})
      .sort((left, right) => Number(left[1]) - Number(right[1]))
      .map(([key]) => actionMap[key])
      .filter(Boolean);
    return uniquePracticeItems([
      ...weakest.slice(0, 2),
      gaps.length
        ? bi(`将“${gaps[0]}”整理成 3 分钟讲解，并补一个可验证案例。`, `Turn “${gaps[0]}” into a three-minute explanation with one verifiable example.`)
        : bi("完成一次同岗位新题训练，验证本轮修正是否能迁移。", "Run one new question from the same role to test whether the correction transfers."),
    ]).slice(0, 3);
  }

  function practiceAnswerReviewHtml(group, index) {
    const answer = group.main;
    const evaluation = answer.evaluation || {};
    const hits = uniquePracticeItems(evaluation.hits || []);
    const gaps = uniquePracticeItems(evaluation.blindspots || []);
    const tokens = practiceKnowledgeTokens(answer);
    const reference = String(answer.knowledge?.reference || "");
    return `
      <details class="practice-answer-review" ${index === 0 ? "open" : ""}>
        <summary>
          <span class="practice-answer-index">Q${String(index + 1).padStart(2, "0")}</span>
          <strong>${esc(answer.question)}</strong>
          <span class="practice-answer-score">${Number(evaluation.score || 0)}</span>
          <svg aria-hidden="true"><use href="#icon-chevron-right"></use></svg>
        </summary>
        <div class="practice-answer-review__body">
          <section class="practice-answer-copy">
            <span>${bi("你的回答", "YOUR ANSWER")}</span>
            <p>${esc(answer.answer)}</p>
          </section>
          <div class="practice-answer-signals">
            <div>
              <span>${bi("已命中", "COVERED")}</span>
              <p>${(hits.length ? hits : [bi("整体方向", "General direction")]).map((item) => `<b class="is-hit">${esc(item)}</b>`).join("")}</p>
            </div>
            <div>
              <span>${bi("待补齐", "TO BUILD")}</span>
              <p>${(gaps.length ? gaps : [bi("证据与验证", "Evidence and validation")]).map((item) => `<b class="is-gap">${esc(item)}</b>`).join("")}</p>
            </div>
          </div>
          <section class="practice-answer-feedback">
            <span>${bi("考官反馈", "EXAMINER FEEDBACK")}</span>
            <p>${esc(evaluation.comment || "")}</p>
          </section>
          <section class="practice-answer-knowledge">
            <div>
              <span>${bi("知识点定位", "KNOWLEDGE MAP")}</span>
              <div>${(tokens.length ? tokens : [answer.question]).map((item) => `<b>${esc(item)}</b>`).join("")}</div>
            </div>
            ${reference ? `<div class="practice-answer-reference"><span>${bi("参考框架", "REFERENCE")}</span><p>${esc(reference)}</p></div>` : ""}
          </section>
          ${group.follows.length ? `
            <section class="practice-answer-followups">
              <span>${bi(`追问链路 ${group.follows.length} 轮`, `${group.follows.length} FOLLOW-UPS`)}</span>
              ${group.follows.map((follow) => `
                <article>
                  <div><strong>${esc(follow.question)}</strong><b>${Number(follow.evaluation?.score || 0)}</b></div>
                  <p>${esc(follow.answer)}</p>
                  <small>${esc(follow.evaluation?.comment || "")}</small>
                </article>`).join("")}
            </section>` : ""}
        </div>
      </details>`;
  }

  function renderPracticeSummaryDetails(groups, summary) {
    const root = $("#practiceSummaryDetails");
    if (!groups.length) {
      root.innerHTML = `
        <div class="practice-summary-empty">
          <svg aria-hidden="true"><use href="#icon-alert"></use></svg>
          <span>${bi("本轮没有可展示的答题记录。", "No answer records are available for this session.")}</span>
        </div>`;
      return;
    }
    const gaps = uniquePracticeItems(
      groups.flatMap((group) => [
        ...(group.main.evaluation?.blindspots || []),
        ...group.follows.flatMap((item) => item.evaluation?.blindspots || []),
      ])
    ).slice(0, 8);
    const knowledge = uniquePracticeItems(
      groups.flatMap((group) => practiceKnowledgeTokens(group.main))
    ).slice(0, 12);
    const actions = practiceWeakActions(summary, gaps);
    root.innerHTML = `
      <section class="practice-knowledge-review">
        <header>
          <span>${bi("知识复盘", "KNOWLEDGE REVIEW")}</span>
          <strong>${bi("把本轮暴露的盲点，转换成下一轮可验证的知识清单。", "Turn this session's gaps into a verifiable review list.")}</strong>
        </header>
        <div class="practice-knowledge-review__grid">
          <article>
            <span>${bi("优先复习顺序", "REVIEW ORDER")}</span>
            <ol>${(gaps.length ? gaps : [bi("暂未发现明显盲点", "No clear knowledge gap found")]).slice(0, 5).map((item) => `<li>${esc(item)}</li>`).join("")}</ol>
          </article>
          <article>
            <span>${bi("本轮知识网络", "KNOWLEDGE NETWORK")}</span>
            <div>${(knowledge.length ? knowledge : [bi("岗位核心知识", "Role fundamentals")]).map((item) => `<b>${esc(item)}</b>`).join("")}</div>
          </article>
          <article>
            <span>${bi("下一步行动", "NEXT ACTIONS")}</span>
            <ol>${actions.map((item) => `<li>${esc(item)}</li>`).join("")}</ol>
          </article>
        </div>
      </section>
      <section class="practice-answer-section">
        <header>
          <span>${bi("逐题复盘", "ANSWER REVIEW")}</span>
          <strong>${bi("回答、追问、反馈和知识框架都在同一条证据链里。", "Answers, follow-ups, feedback, and knowledge sit in one evidence trail.")}</strong>
        </header>
        <div class="practice-answer-list">
          ${groups.map((group, index) => practiceAnswerReviewHtml(group, index)).join("")}
        </div>
      </section>`;
  }

  async function downloadPracticeReport() {
    if (!practice?.sid) {
      toast(bi("请先完成一轮训练", "Complete a practice session first"), "error");
      return;
    }
    const button = $("#downloadPracticeReportButton");
    setBusy(button, true);
    try {
      const response = await api(`/api/arena/report/${encodeURIComponent(practice.sid)}`);
      const blob = await response.blob();
      const date = new Date().toISOString().slice(0, 10).replaceAll("-", "");
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `interview_review_${date}.pdf`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 2000);
      toast(bi("面试报告已下载", "Interview report downloaded"), "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function setPracticeRecordingStatus(active, message = "") {
    const status = $("#practiceRecordingStatus");
    if (!status) return;
    status.hidden = !active;
    const label = status.querySelector("span");
    if (label && message) label.textContent = message;
  }

  function discardPracticeRecording() {
    cancelAnimationFrame(practiceAudioFrame);
    practiceAudioFrame = 0;
    practiceAudioResizeObserver?.disconnect();
    practiceAudioResizeObserver = null;
    const recorder = practiceAudioRecorder;
    practiceAudioRecorder = null;
    if (recorder && recorder.state !== "inactive") {
      recorder.ondataavailable = null;
      recorder.onstop = null;
      try {
        recorder.stop();
      } catch {}
    }
    practiceAudioStream?.getTracks().forEach((track) => track.stop());
    practiceAudioStream = null;
    practiceAudioChunks = [];
    if (practiceAudioElement) {
      practiceAudioElement.pause();
      practiceAudioElement.removeAttribute("src");
      practiceAudioElement.load();
    }
    practiceAudioElement = null;
    if (practiceAudioUrl) URL.revokeObjectURL(practiceAudioUrl);
    practiceAudioUrl = "";
    practiceAudioBlob = null;
    practiceAudioPeaks = [];
    practiceRecordingRequested = false;
    practiceRecordingError = "";
    setPracticeRecordingStatus(false);
  }

  async function beginPracticeRecording() {
    const toggle = $("#practiceRecordToggle");
    if (!toggle?.checked) return;
    practiceRecordingRequested = true;
    const preferredTypes = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/mp4",
    ];
    const mimeType = preferredTypes.find((type) => window.MediaRecorder?.isTypeSupported?.(type)) || "";
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      practiceRecordingRequested = false;
      practiceRecordingError = bi("当前浏览器不支持录音。", "This browser does not support audio recording.");
      toggle.checked = false;
      toast(practiceRecordingError, "error");
      return;
    }
    try {
      practiceAudioStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      practiceAudioChunks = [];
      practiceAudioRecorder = new MediaRecorder(
        practiceAudioStream,
        mimeType ? { mimeType } : undefined
      );
      practiceAudioRecorder.addEventListener("dataavailable", (event) => {
        if (event.data?.size) practiceAudioChunks.push(event.data);
      });
      practiceAudioRecorder.start(1000);
      setPracticeRecordingStatus(true);
    } catch {
      practiceRecordingRequested = false;
      practiceRecordingError = bi("未获得麦克风权限，本次训练将继续但不录音。", "Microphone access was not granted; practice will continue without recording.");
      toggle.checked = false;
      practiceAudioStream?.getTracks().forEach((track) => track.stop());
      practiceAudioStream = null;
      toast(practiceRecordingError, "error");
    }
  }

  async function extractPracticeAudioPeaks(blob) {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) return [];
    const context = new AudioContextClass();
    try {
      const buffer = await context.decodeAudioData(await blob.arrayBuffer());
      const channel = buffer.getChannelData(0);
      const buckets = 280;
      const step = Math.max(1, Math.floor(channel.length / buckets));
      const peaks = [];
      let maximum = 0;
      for (let bucket = 0; bucket < buckets; bucket += 1) {
        let sum = 0;
        const start = bucket * step;
        const end = Math.min(channel.length, start + step);
        for (let index = start; index < end; index += 1) sum += channel[index] ** 2;
        const value = Math.sqrt(sum / Math.max(end - start, 1));
        peaks.push(value);
        maximum = Math.max(maximum, value);
      }
      return peaks.map((value) => Math.max(0.04, value / Math.max(maximum, 0.001)));
    } finally {
      await context.close().catch(() => {});
    }
  }

  async function finalizePracticeRecording() {
    if (!practiceRecordingRequested) {
      $("#practiceRecordingPanel").hidden = true;
      return;
    }
    const panel = $("#practiceRecordingPanel");
    panel.hidden = false;
    panel.innerHTML = `<div class="practice-recording-loading"><i></i><span>${bi("正在生成语音复盘…", "Preparing audio review…")}</span></div>`;
    const recorder = practiceAudioRecorder;
    try {
      if (recorder && recorder.state !== "inactive") {
        await new Promise((resolve) => {
          recorder.addEventListener("stop", resolve, { once: true });
          recorder.stop();
        });
      }
      practiceAudioStream?.getTracks().forEach((track) => track.stop());
      practiceAudioStream = null;
      practiceAudioRecorder = null;
      practiceAudioBlob = new Blob(practiceAudioChunks, {
        type: recorder?.mimeType || practiceAudioChunks[0]?.type || "audio/webm",
      });
      practiceAudioChunks = [];
      if (!practiceAudioBlob.size) throw new Error(bi("没有录到有效音频", "No audio was recorded"));
      practiceAudioUrl = URL.createObjectURL(practiceAudioBlob);
      practiceAudioPeaks = await extractPracticeAudioPeaks(practiceAudioBlob).catch(() => []);
      renderPracticeRecordingPanel();
    } catch (error) {
      practiceRecordingError = String(error.message || error);
      renderPracticeRecordingPanel();
    } finally {
      setPracticeRecordingStatus(false);
    }
  }

  function formatPracticeAudioTime(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return "00:00";
    const minutes = Math.floor(seconds / 60);
    return `${String(minutes).padStart(2, "0")}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
  }

  function drawPracticeWaveform(canvas, progress = 0) {
    if (!canvas) return;
    const width = Math.max(canvas.clientWidth, 280);
    const height = Math.max(canvas.clientHeight, 78);
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    const context = canvas.getContext("2d");
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    const peaks = practiceAudioPeaks.length ? practiceAudioPeaks : Array.from({ length: 72 }, (_, index) => 0.15 + ((index * 17) % 28) / 42);
    const slot = width / peaks.length;
    const barWidth = Math.max(1.5, slot * 0.58);
    peaks.forEach((peak, index) => {
      const x = index * slot + (slot - barWidth) / 2;
      const barHeight = Math.max(3, peak * (height - 18));
      context.fillStyle = index / peaks.length <= progress ? "#6d9dc8" : "rgba(17, 20, 21, .16)";
      context.beginPath();
      if (context.roundRect) {
        context.roundRect(x, (height - barHeight) / 2, barWidth, barHeight, barWidth / 2);
      } else {
        context.rect(x, (height - barHeight) / 2, barWidth, barHeight);
      }
      context.fill();
    });
    const cursorX = Math.min(width - 1, Math.max(0, progress * width));
    context.fillStyle = "#ddfe29";
    context.fillRect(cursorX, 5, 2, height - 10);
  }

  function renderPracticeRecordingPanel() {
    const panel = $("#practiceRecordingPanel");
    if (!practiceRecordingRequested) {
      panel.hidden = true;
      return;
    }
    if (!practiceAudioUrl) {
      panel.hidden = false;
      panel.innerHTML = `
        <div class="practice-recording-unavailable">
          <svg aria-hidden="true"><use href="#icon-mic"></use></svg>
          <span>${esc(practiceRecordingError || bi("本次没有可回放的录音。", "No audio recording is available."))}</span>
        </div>`;
      return;
    }
    panel.hidden = false;
    const extension = practiceAudioBlob?.type.includes("mp4") ? "m4a" : "webm";
    panel.innerHTML = `
      <div class="practice-recording-panel__head">
        <div>
          <span>${bi("语音复盘", "AUDIO REVIEW")}</span>
          <strong>${bi("听回你的表达节奏与语气", "Review your pace and tone")}</strong>
        </div>
        <span class="practice-recording-local"><i></i>${bi("仅本机", "LOCAL ONLY")}</span>
      </div>
      <div class="practice-waveform-player">
        <button class="practice-waveform-play" type="button" aria-label="${bi("播放录音", "Play recording")}">
          <svg aria-hidden="true"><use href="#icon-play"></use></svg>
        </button>
        <div class="practice-waveform-main">
          <div class="practice-waveform-track" role="slider" tabindex="0" aria-label="${bi("录音播放进度", "Audio playback position")}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0">
            <canvas></canvas>
          </div>
          <div class="practice-waveform-time"><span>00:00</span><span>00:00</span></div>
        </div>
        <a class="practice-waveform-download" href="${practiceAudioUrl}" download="practice_audio_review.${extension}" aria-label="${bi("下载录音", "Download audio")}">
          <svg aria-hidden="true"><use href="#icon-download"></use></svg>
        </a>
      </div>`;
    const audio = new Audio(practiceAudioUrl);
    practiceAudioElement = audio;
    audio.preload = "metadata";
    const playButton = panel.querySelector(".practice-waveform-play");
    const track = panel.querySelector(".practice-waveform-track");
    const canvas = panel.querySelector("canvas");
    const timeLabels = panel.querySelectorAll(".practice-waveform-time span");
    let dragging = false;
    const paint = () => {
      const duration = Number.isFinite(audio.duration) ? audio.duration : 0;
      const progress = duration ? Math.min(1, audio.currentTime / duration) : 0;
      drawPracticeWaveform(canvas, progress);
      timeLabels[0].textContent = formatPracticeAudioTime(audio.currentTime);
      timeLabels[1].textContent = formatPracticeAudioTime(duration);
      track.setAttribute("aria-valuenow", String(Math.round(progress * 100)));
      track.setAttribute("aria-valuetext", `${formatPracticeAudioTime(audio.currentTime)} / ${formatPracticeAudioTime(duration)}`);
    };
    const animate = () => {
      paint();
      if (!audio.paused && !audio.ended) practiceAudioFrame = requestAnimationFrame(animate);
    };
    const setPlaying = (playing) => {
      playButton.innerHTML = `<svg aria-hidden="true"><use href="#icon-${playing ? "pause" : "play"}"></use></svg>`;
      playButton.setAttribute("aria-label", playing ? bi("暂停录音", "Pause recording") : bi("播放录音", "Play recording"));
    };
    playButton.addEventListener("click", async () => {
      if (audio.paused) {
        try {
          await audio.play();
          setPlaying(true);
          cancelAnimationFrame(practiceAudioFrame);
          animate();
        } catch {
          toast(bi("录音暂时无法播放", "Audio could not be played"), "error");
        }
      } else {
        audio.pause();
        setPlaying(false);
        paint();
      }
    });
    const seek = (event) => {
      if (!Number.isFinite(audio.duration) || !audio.duration) return;
      const rect = track.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
      audio.currentTime = ratio * audio.duration;
      paint();
    };
    track.addEventListener("pointerdown", (event) => {
      dragging = true;
      track.setPointerCapture(event.pointerId);
      seek(event);
    });
    track.addEventListener("pointermove", (event) => {
      if (dragging) seek(event);
    });
    const finishSeek = (event) => {
      dragging = false;
      if (track.hasPointerCapture(event.pointerId)) track.releasePointerCapture(event.pointerId);
    };
    track.addEventListener("pointerup", finishSeek);
    track.addEventListener("pointercancel", finishSeek);
    track.addEventListener("keydown", (event) => {
      if (!audio.duration) return;
      const step = event.shiftKey ? 10 : 3;
      if (event.key === "ArrowRight") audio.currentTime = Math.min(audio.duration, audio.currentTime + step);
      else if (event.key === "ArrowLeft") audio.currentTime = Math.max(0, audio.currentTime - step);
      else if (event.key === "Home") audio.currentTime = 0;
      else if (event.key === "End") audio.currentTime = audio.duration;
      else return;
      event.preventDefault();
      paint();
    });
    audio.addEventListener("loadedmetadata", paint);
    audio.addEventListener("ended", () => {
      setPlaying(false);
      cancelAnimationFrame(practiceAudioFrame);
      paint();
    });
    audio.addEventListener("pause", () => setPlaying(false));
    practiceAudioResizeObserver?.disconnect();
    if ("ResizeObserver" in window) {
      practiceAudioResizeObserver = new ResizeObserver(paint);
      practiceAudioResizeObserver.observe(track);
    }
    requestAnimationFrame(paint);
  }

  function ensurePracticeRecognition() {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) return null;
    if (!practiceRecognition) {
      practiceRecognition = new Recognition();
      practiceRecognition.continuous = true;
      practiceRecognition.interimResults = true;
      practiceRecognition.onstart = () => {
        practiceListening = true;
        practiceFinishingVoice = false;
        $("#practiceVoiceButton").classList.add("is-listening");
        $("#practiceVoiceButton").innerHTML = `<svg><use href="#icon-mic"></use></svg><span>${bi("结束语音", "Stop voice")}</span>`;
        $("#voiceStatus").textContent = bi("正在聆听，停顿 5 秒自动提交", "Listening; five seconds of silence submits");
        resetPracticeSilence();
      };
      practiceRecognition.onresult = (event) => {
        if (practiceFinishingVoice) return;
        let finalText = "";
        let interim = "";
        for (let index = 0; index < event.results.length; index += 1) {
          const chunk = event.results[index][0].transcript;
          if (event.results[index].isFinal) finalText += chunk;
          else interim += chunk;
        }
        $("#practiceAnswer").value = [practiceVoiceBase, finalText + interim].filter(Boolean).join(" ").trim();
        resetPracticeSilence();
        if (finalText && ENDING_RE.test(finalText.trim())) {
          $("#practiceAnswer").value = $("#practiceAnswer").value.replace(ENDING_RE, "").trim();
          finishPracticeVoice();
        }
      };
      practiceRecognition.onerror = (event) => {
        if (["not-allowed", "service-not-allowed"].includes(event.error)) {
          toast(bi("请允许麦克风权限", "Allow microphone access"), "error");
          stopPracticeVoice(true);
        }
      };
      practiceRecognition.onend = () => {
        if (!practiceFinishingVoice) {
          practiceListening = false;
          $("#practiceVoiceButton").classList.remove("is-listening");
          $("#practiceVoiceButton").innerHTML = `<svg><use href="#icon-mic"></use></svg><span>${bi("语音作答", "Answer by voice")}</span>`;
        }
      };
    }
    practiceRecognition.lang = lang() === "en" ? "en-US" : "zh-CN";
    return practiceRecognition;
  }

  function togglePracticeVoice() {
    if (practiceListening) {
      finishPracticeVoice();
      return;
    }
    const recognition = ensurePracticeRecognition();
    if (!recognition) {
      toast(bi("请使用支持语音识别的浏览器", "Use a browser that supports speech recognition"), "error");
      return;
    }
    speechSynthesis?.cancel();
    practiceVoiceBase = $("#practiceAnswer").value.trim();
    practiceFinishingVoice = false;
    try {
      recognition.start();
    } catch {
      toast(bi("语音启动失败", "Voice could not start"), "error");
    }
  }

  function resetPracticeSilence() {
    clearTimeout(practiceSilenceTimer);
    if (!practiceListening || practiceFinishingVoice) return;
    practiceSilenceTimer = setTimeout(() => {
      if ($("#practiceAnswer").value.trim()) finishPracticeVoice();
      else stopPracticeVoice(true);
    }, VOICE_SILENCE_MS);
  }

  function stopPracticeVoice(silent = false) {
    clearTimeout(practiceSilenceTimer);
    practiceListening = false;
    practiceFinishingVoice = false;
    try {
      practiceRecognition?.stop();
    } catch {}
    $("#practiceVoiceButton").classList.remove("is-listening");
    $("#practiceVoiceButton").innerHTML = `<svg><use href="#icon-mic"></use></svg><span>${bi("语音作答", "Answer by voice")}</span>`;
    if (!silent) $("#voiceStatus").textContent = bi("语音已停止", "Voice stopped");
  }

  function finishPracticeVoice() {
    if (practiceFinishingVoice) return;
    practiceFinishingVoice = true;
    clearTimeout(practiceSilenceTimer);
    try {
      practiceRecognition?.stop();
    } catch {}
    const text = $("#practiceAnswer").value.replace(ENDING_RE, "").trim();
    $("#practiceAnswer").value = text;
    practiceListening = false;
    $("#practiceVoiceButton").classList.remove("is-listening");
    $("#practiceVoiceButton").innerHTML = `<svg><use href="#icon-mic"></use></svg><span>${bi("语音作答", "Answer by voice")}</span>`;
    if (text) setTimeout(submitPractice, 80);
  }

  function speakText(text) {
    if (!text || !("speechSynthesis" in window)) return;
    speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = lang() === "en" ? "en-US" : "zh-CN";
    utterance.rate = 1.02;
    const voice = speechSynthesis.getVoices().find((item) =>
      item.lang.toLowerCase().startsWith(lang() === "en" ? "en" : "zh")
    );
    if (voice) utterance.voice = voice;
    speechSynthesis.speak(utterance);
  }

  function renderRadar(canvasId, labels, values) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || typeof Chart === "undefined") return;
    if (charts[canvasId]) charts[canvasId].destroy();
    charts[canvasId] = new Chart(canvas, {
      type: "radar",
      data: {
        labels,
        datasets: [{
          data: values.map((value) => Math.max(0, Math.min(100, Number(value) || 0))),
          borderColor: "#82AED5",
          backgroundColor: "rgba(10,92,255,.12)",
          pointBackgroundColor: "#111415",
          pointBorderColor: "#fff",
          borderWidth: 2,
          pointRadius: 3,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 700, easing: "easeOutQuart" },
        plugins: { legend: { display: false } },
        scales: { r: { min: 0, max: 100, ticks: { display: false }, grid: { color: "rgba(17,20,21,.08)" }, angleLines: { color: "rgba(17,20,21,.08)" }, pointLabels: { color: "#3f484d", font: { size: 11 } } } },
      },
    });
  }

  // DATA CANVAS
  function arrayBufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    const chunk = 0x8000;
    for (let index = 0; index < bytes.length; index += chunk) {
      binary += String.fromCharCode(...bytes.subarray(index, index + chunk));
    }
    return btoa(binary);
  }

  function formatDataNumber(value, digits = 2) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return new Intl.NumberFormat(lang() === "en" ? "en-US" : "zh-CN", {
      maximumFractionDigits: digits,
    }).format(number);
  }

  function dataMetricUnit(fieldName = "") {
    return /率|比例|占比|rate|percent/i.test(String(fieldName)) ? "%" : "";
  }

  function numericStats(values) {
    const numbers = values
      .map(Number)
      .filter((value) => Number.isFinite(value))
      .sort((a, b) => a - b);
    if (!numbers.length) return null;
    const count = numbers.length;
    const mean = numbers.reduce((sum, value) => sum + value, 0) / count;
    const middle = Math.floor(count / 2);
    const median = count % 2 ? numbers[middle] : (numbers[middle - 1] + numbers[middle]) / 2;
    const variance = count > 1
      ? numbers.reduce((sum, value) => sum + (value - mean) ** 2, 0) / (count - 1)
      : 0;
    const standardDeviation = Math.sqrt(variance);
    const margin = count > 1 ? 1.96 * standardDeviation / Math.sqrt(count) : 0;
    return {
      count,
      mean,
      median,
      standardDeviation,
      lower: mean - margin,
      upper: mean + margin,
    };
  }

  function dataQualityProfile() {
    if (!dataset) return null;
    const columns = dataset.columns || [];
    const rows = dataset.rows || [];
    const missing = columns.reduce((sum, column) => sum + Number(column.missing || 0), 0);
    const signatures = new Set();
    let duplicates = 0;
    rows.forEach((row) => {
      const signature = JSON.stringify(columns.map((column) => row[column.name] ?? null));
      if (signatures.has(signature)) duplicates += 1;
      else signatures.add(signature);
    });
    const typeConflicts = columns.reduce((sum, column) => {
      if (column.type !== "number") return sum;
      return sum + rows.filter((row) => {
        const value = row[column.name];
        return value !== null && value !== "" && !Number.isFinite(Number(value));
      }).length;
    }, 0);
    const missingPenalty = Math.min(30, missing);
    const duplicatePenalty = Math.min(15, duplicates * 2);
    const conflictPenalty = Math.min(10, typeConflicts * 2);
    return {
      missing,
      duplicates,
      typeConflicts,
      score: Math.max(0, 100 - missingPenalty - duplicatePenalty - conflictPenalty),
    };
  }

  function dataIssueKey(issue) {
    return `${issue.type}:${issue.rowIndex}:${issue.field || "*"}`;
  }

  function dataIssueLabel(type) {
    return {
      missing: bi("缺失", "Missing"),
      duplicate: bi("重复", "Duplicate"),
      outlier: bi("异常", "Outlier"),
      type: bi("类型", "Type"),
    }[type] || type;
  }

  function collectDataIssues() {
    if (!dataset) return [];
    const columns = dataset.columns || [];
    const rows = dataset.rows || [];
    const issues = [];

    const firstRows = new Map();
    rows.forEach((row, rowIndex) => {
      const signature = JSON.stringify(columns.map((column) => row[column.name] ?? null));
      if (firstRows.has(signature)) {
        issues.push({
          type: "duplicate",
          rowIndex,
          field: "",
          value: "",
          reason: bi(`与源表第 ${firstRows.get(signature) + 2} 行重复`, `Duplicates source row ${firstRows.get(signature) + 2}`),
        });
      } else {
        firstRows.set(signature, rowIndex);
      }
    });

    columns.forEach((column) => {
      rows.forEach((row, rowIndex) => {
        const raw = row[column.name];
        if (raw === null || raw === "") {
          issues.push({
            type: "missing",
            rowIndex,
            field: column.name,
            value: raw,
            reason: bi("字段为空", "Empty field"),
          });
          return;
        }
        if (column.type === "number" && !Number.isFinite(Number(raw))) {
          issues.push({
            type: "type",
            rowIndex,
            field: column.name,
            value: raw,
            reason: bi("数值字段含非数字内容", "Non-numeric value in a numeric field"),
          });
        }
      });

      if (column.type !== "number") return;
      dataOutlierProfile(column.name).outliers.forEach((item) => {
        issues.push({ ...item, type: "outlier" });
      });
    });

    const order = { duplicate: 0, missing: 1, outlier: 2, type: 3 };
    return issues.sort((a, b) =>
      a.rowIndex - b.rowIndex || (order[a.type] ?? 9) - (order[b.type] ?? 9)
    );
  }

  function unresolvedDataIssues() {
    return currentIssues.filter((issue) => {
      const review = dataAnomalyReviews.get(dataIssueKey(issue));
      return review?.action !== "keep";
    });
  }

  function dataOutlierProfile(fieldName) {
    if (!dataset || !fieldName) return { method: "—", outliers: [] };
    const values = dataset.rows
      .map((row, rowIndex) => {
        const raw = row[fieldName];
        return raw === null || raw === "" ? null : { raw: Number(raw), rowIndex };
      })
      .filter(Boolean)
      .filter((item) => Number.isFinite(item.raw))
      .sort((a, b) => a.raw - b.raw);
    if (values.length < 8) return { method: "样本不足", outliers: [] };
    const quantile = (position) => {
      const index = (values.length - 1) * position;
      const lowerIndex = Math.floor(index);
      const upperIndex = Math.ceil(index);
      const fraction = index - lowerIndex;
      return values[lowerIndex].raw + (values[upperIndex].raw - values[lowerIndex].raw) * fraction;
    };
    const q1 = quantile(0.25);
    const median = quantile(0.5);
    const q3 = quantile(0.75);
    const iqr = q3 - q1;
    const deviations = values
      .map((item) => Math.abs(item.raw - median))
      .sort((a, b) => a - b);
    const mad = deviations[Math.floor((deviations.length - 1) / 2)];
    const lower = iqr > 0 ? q1 - iqr * 1.5 : median - Math.max(mad * 3.5, 1e-9);
    const upper = iqr > 0 ? q3 + iqr * 1.5 : median + Math.max(mad * 3.5, 1e-9);
    const outliers = values
      .filter((item) => item.raw < lower || item.raw > upper)
      .map((item) => {
        const side = item.raw > upper ? (lang() === "en" ? "above upper fence" : "高于上界") : (lang() === "en" ? "below lower fence" : "低于下界");
        return {
          rowIndex: item.rowIndex,
          field: fieldName,
          value: item.raw,
          reason: iqr > 0
            ? `${side} · IQR ${formatDataNumber(iqr)}`
            : `${side} · MAD ${formatDataNumber(mad)}`,
        };
      })
      .slice(0, 500);
    return { method: iqr > 0 ? "IQR 1.5×" : "MAD 3.5×", outliers };
  }

  function groupedConfidence(fieldX, fieldY) {
    if (!dataset || !fieldX || !fieldY) return [];
    const groups = new Map();
    dataset.rows.forEach((row) => {
      const key = row[fieldX];
      const value = Number(row[fieldY]);
      if (key === null || key === "" || !Number.isFinite(value)) return;
      const name = String(key);
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(value);
    });
    return [...groups.entries()]
      .map(([label, values]) => ({ label, ...numericStats(values) }))
      .filter((item) => item.count)
      .sort((a, b) => b.mean - a.mean)
      .slice(0, 5);
  }

  function renderDataSchema() {
    const list = $("#dataSchemaList");
    if (!list) return;
    if (!dataset) {
      list.innerHTML = "";
      return;
    }
    list.innerHTML = dataset.columns
      .map((column) => {
        const label = column.type === "number"
          ? (/率|比例|rate|percent/i.test(column.name) ? bi("百分比", "Percent") : bi("数值", "Number"))
          : column.type === "date"
            ? bi("日期", "Date")
            : bi("分类", "Category");
        return `<div class="data-schema-row"><span>${esc(column.name)}</span><span>${label}</span></div>`;
      })
      .join("");
  }

  function renderDataAnomalies() {
    const body = $("#dataAnomalyRows");
    if (!body) return;

    const counts = {
      all: currentIssues.length,
      missing: currentIssues.filter((item) => item.type === "missing").length,
      duplicate: currentIssues.filter((item) => item.type === "duplicate").length,
      outlier: currentIssues.filter((item) => item.type === "outlier").length,
      type: currentIssues.filter((item) => item.type === "type").length,
    };
    ["all", "missing", "duplicate", "outlier", "type"].forEach((type) => {
      const node = $(`#dataIssueCount${type[0].toUpperCase()}${type.slice(1)}`);
      if (node) node.textContent = formatDataNumber(counts[type], 0);
    });
    $$("[data-issue-filter]").forEach((button) =>
      button.classList.toggle("is-active", button.dataset.issueFilter === dataIssueFilter)
    );
    $("#dataAnomalyMethod").textContent = dataset
      ? bi(`${counts.all} 个问题`, `${counts.all} issues`)
      : bi("等待分析", "Waiting");
    $("#exportIssuesButton").disabled = !dataset || !counts.all;
    $("#exportCorrectedButton").disabled = !dataset;
    $("#reanalyzeDataButton").disabled = !dataset;

    const visible = dataIssueFilter === "all"
      ? currentIssues
      : currentIssues.filter((item) => item.type === dataIssueFilter);
    if (!visible.length) {
      body.innerHTML = `<tr><td colspan="5" class="data-table-empty">${dataset
        ? bi(dataIssueFilter === "all" ? "未发现可处理的数据问题" : "当前筛选没有问题", dataIssueFilter === "all" ? "No data issues found" : "No issues in this filter")
        : bi("导入数据后显示", "Import data to inspect")}</td></tr>`;
      $("#dataAnomalyDetail").hidden = true;
      return;
    }
    body.innerHTML = visible
      .slice(0, 500)
      .map((item) => {
        const key = dataIssueKey(item);
        const review = dataAnomalyReviews.get(key);
        const suffix = dataMetricUnit(item.field || "");
        const value = item.type === "duplicate"
          ? bi("整行", "Whole row")
          : item.value === null || item.value === ""
            ? "—"
            : item.type === "outlier"
              ? `${formatDataNumber(item.value)}${suffix}`
              : String(item.value);
        return `<tr class="${review ? "is-reviewed" : ""}">
        <td><span class="data-issue-row-number">${item.rowIndex + 2}</span></td>
        <td><span class="data-issue-badge" data-issue-kind="${esc(item.type)}">${esc(dataIssueLabel(item.type))}</span></td>
        <td><span class="data-issue-field"><strong>${esc(item.field || bi("整行", "Whole row"))}</strong><small title="${esc(String(item.value ?? "—"))}">${esc(value)}</small></span></td>
        <td><span class="data-issue-reason" title="${esc(item.reason)}">${esc(item.reason)}</span></td>
        <td><button class="data-verify-button ${review ? "is-reviewed" : ""}" type="button" data-issue-key="${esc(key)}">${esc(review?.label || bi("处理", "Fix"))}</button></td>
      </tr>`;
      })
      .join("");
  }

  function renderDataConfidence(fieldX, fieldY) {
    const list = $("#dataConfidenceList");
    if (!list) return;
    const groups = groupedConfidence(fieldX, fieldY);
    if (!groups.length) {
      list.innerHTML = `<div class="data-inline-empty">${bi("生成图表后显示分组置信区间", "Group intervals appear after a chart is generated")}</div>`;
      return;
    }
    const suffix = dataMetricUnit(fieldY);
    list.innerHTML = groups
      .map((group) => `<div class="data-confidence-item">
        <span>${esc(group.label)}</span>
        <strong>${formatDataNumber(group.mean)}${suffix}</strong>
        <small>${group.count > 1 ? `${formatDataNumber(group.lower)}–${formatDataNumber(group.upper)}${suffix} · n=${group.count}` : bi("n=1 · 样本不足", "n=1 · insufficient sample")}</small>
      </div>`)
      .join("");
  }

  function dataAnalysisDisplayLabel(analysis) {
    return analysis?.alias || analysis?.label || analysis?.title || analysis?.question || bi("数据分析", "Data analysis");
  }

  function normalizeDataAnalysisSelection(items) {
    const seen = new Set();
    return (Array.isArray(items) ? items : [])
      .filter((item) => {
        const id = String(item?.id || "");
        if (!id || seen.has(id)) return false;
        seen.add(id);
        return true;
      })
      .slice(0, 5);
  }

  function setDataAnalysisSelection(items) {
    dataAnalysisSelection = normalizeDataAnalysisSelection(items);
    renderDataAssistantContext();
  }

  function renderDataAssistantContext() {
    $$("[data-assistant-context]").forEach((node) => {
      if (!dataAnalysisSelection.length) {
        node.hidden = true;
        node.innerHTML = "";
        return;
      }
      const count = dataAnalysisSelection.length;
      const primary = dataAnalysisSelection[0];
      const title = count === 1
        ? dataAnalysisDisplayLabel(primary)
        : bi(`对比 ${count} 份分析`, `Compare ${count} analyses`);
      const detail = count === 1
        ? primary.dataset_name || dataset?.filename || ""
        : dataAnalysisSelection
          .slice(0, 3)
          .map(dataAnalysisDisplayLabel)
          .join(" · ");
      node.hidden = false;
      node.innerHTML = `
        <span>${count === 1 ? bi("正在讨论", "Discussing") : bi("已选择", "Selected")}</span>
        <strong>${esc(title)}</strong>
        <small title="${esc(detail)}">${esc(detail)}</small>
        <button type="button" data-clear-data-context aria-label="${bi("清除分析上下文", "Clear analysis context")}">×</button>`;
    });
  }

  async function loadDataAnalysisHistory() {
    if (!currentUser) {
      dataAnalysisHistory = [];
      renderDataAnalysisHistory();
      return;
    }
    try {
      const data = await api("/api/data/analyses?limit=40");
      dataAnalysisHistory = data.items || [];
    } catch {
      dataAnalysisHistory = [];
    }
    renderDataAnalysisHistory();
  }

  function renderDataAnalysisHistory() {
    const node = $("#dataAnalysisHistory");
    if (!node) return;
    $("#dataAnalysisHistoryCount").textContent = String(dataAnalysisHistory.length);
    const selectedIds = new Set(dataAnalysisSelection.map((item) => item.id));
    const compareButton = $("#compareDataAnalysesButton");
    if (compareButton) {
      compareButton.disabled = dataAnalysisSelection.length < 2;
      const label = compareButton.querySelector("span");
      if (label) {
        label.textContent = dataAnalysisSelection.length
          ? bi(`对比 ${dataAnalysisSelection.length} 份`, `Compare ${dataAnalysisSelection.length}`)
          : bi("对比所选", "Compare selected");
      }
    }
    node.innerHTML = dataAnalysisHistory.length
      ? dataAnalysisHistory.map((analysis) => `
        <article class="data-analysis-history-item ${currentAnalysis?.analysis_id === analysis.id ? "is-current" : ""} ${selectedIds.has(analysis.id) ? "is-selected" : ""}" data-data-analysis-id="${esc(analysis.id)}">
          <label class="data-analysis-select" title="${bi("选择用于对比", "Select for comparison")}">
            <input type="checkbox" data-select-data-analysis="${esc(analysis.id)}" ${selectedIds.has(analysis.id) ? "checked" : ""}>
            <i aria-hidden="true"></i>
          </label>
          <div class="data-analysis-history-copy">
            <span>${esc(analysis.dataset_name || bi("数据集", "Dataset"))}</span>
            <strong>${esc(dataAnalysisDisplayLabel(analysis))}</strong>
            <small>${esc(analysis.summary || analysis.question || "")}</small>
          </div>
          <time>${esc(formatDate(analysis.created_at, true))}</time>
          <div class="data-analysis-history-actions">
            <button type="button" data-chat-data-analysis="${esc(analysis.id)}">${bi("问 Pilo", "Ask Pilo")}</button>
            <button type="button" data-rename-data-analysis="${esc(analysis.id)}">${bi("命名", "Name")}</button>
          </div>
        </article>`).join("")
      : `<div class="data-analysis-history-empty">${bi("完成一次分析后，可在这里继续引用。", "Run an analysis to reference it here.")}</div>`;
  }

  function openAnalysisWithPilo(analysis) {
    setDataAnalysisSelection([analysis]);
    openMemoryPet(true);
  }

  function toggleDataAnalysisSelection(analysisId, selected) {
    const analysis = dataAnalysisHistory.find((item) => item.id === analysisId)
      || (currentAnalysis?.analysis_id === analysisId ? currentAnalysis.analysis || currentAnalysis : null);
    if (!analysis) return;
    if (selected && dataAnalysisSelection.length >= 5) {
      toast(bi("一次最多对比 5 份分析", "Compare up to 5 analyses at once"), "error");
      renderDataAnalysisHistory();
      return;
    }
    setDataAnalysisSelection(
      selected
        ? [...dataAnalysisSelection, analysis]
        : dataAnalysisSelection.filter((item) => item.id !== analysisId)
    );
    renderDataAnalysisHistory();
  }

  function compareSelectedDataAnalyses() {
    if (dataAnalysisSelection.length < 2) return;
    renderDataAssistantContext();
    openMemoryPet(true);
    const prompt = bi(
      `对比我选中的 ${dataAnalysisSelection.length} 份分析，说明样本、口径、核心结果、数据质量和结论边界。`,
      `Compare the ${dataAnalysisSelection.length} selected analyses across sample, method, key result, data quality, and conclusion boundaries.`
    );
    sendAssistantMessage(prompt, "pet");
  }

  async function renameDataAnalysis(analysisId) {
    const analysis = dataAnalysisHistory.find((item) => item.id === analysisId)
      || (currentAnalysis?.analysis_id === analysisId ? currentAnalysis.analysis || currentAnalysis : null);
    if (!analysis) return;
    const alias = window.prompt(
      bi("给这次分析起一个容易记住的名称", "Name this analysis"),
      analysis.alias || analysis.title || analysis.question || ""
    );
    if (alias === null) return;
    try {
      const data = await api(`/api/data/analyses/${encodeURIComponent(analysisId)}`, {
        method: "PATCH",
        body: { alias: alias.trim() },
      });
      if (data.code === -1) throw new Error(data.error);
      if (currentAnalysis?.analysis_id === analysisId) {
        currentAnalysis.analysis = data.analysis;
        currentAnalysis.analysis_label = dataAnalysisDisplayLabel(data.analysis);
      }
      dataAnalysisSelection = dataAnalysisSelection.map((item) =>
        item.id === analysisId ? data.analysis : item
      );
      await loadDataAnalysisHistory();
      renderDataAssistantContext();
      toast(bi("分析名称已更新", "Analysis name updated"), "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function updateDataDiagnostics(fieldX = "", fieldY = "") {
    if (!dataset) return;
    const numeric = dataset.columns.find((column) => column.type === "number");
    const dimension = dataset.columns.find((column) => column.type !== "number");
    const metricField = fieldY || $("#chartY")?.value || numeric?.name || "";
    const groupField = fieldX || $("#chartX")?.value || dimension?.name || "";
    const metricValues = dataset.rows
      .map((row) => Number(row[metricField]))
      .filter((value) => Number.isFinite(value));
    const overall = numericStats(metricValues);
    const profile = dataQualityProfile();
    const outlierProfile = dataOutlierProfile(metricField);
    currentIssues = collectDataIssues();
    currentAnomalies = currentIssues.filter((issue) => issue.type === "outlier");
    const adjustedScore = Math.max(0, profile.score - Math.min(12, currentAnomalies.length * 2));
    currentDataProfile = {
      ...profile,
      method: outlierProfile.method,
      score: adjustedScore,
      overall,
      issues: currentIssues,
    };

    $("#dataMetricRows").textContent = formatDataNumber(dataset.rows.length, 0);
    const metricSuffix = dataMetricUnit(metricField);
    $("#dataMetricMedian").textContent = overall ? `${formatDataNumber(overall.median)}${metricSuffix}` : "—";
    $("#dataMetricCi").textContent = overall ? `${formatDataNumber(overall.lower)}–${formatDataNumber(overall.upper)}${metricSuffix}` : "—";
    $("#dataMetricOutliers").textContent = formatDataNumber(unresolvedDataIssues().length, 0);
    $("#dataMissingCount").textContent = formatDataNumber(profile.missing, 0);
    $("#dataDuplicateCount").textContent = formatDataNumber(profile.duplicates, 0);
    $("#dataTypeConflictCount").textContent = formatDataNumber(profile.typeConflicts, 0);
    $("#dataOutlierCount").textContent = formatDataNumber(currentAnomalies.length, 0);
    $("#dataQualityScore").textContent = formatDataNumber(adjustedScore, 0);
    $("#dataQualityScoreLabel").textContent = `${adjustedScore} / 100`;
    const length = 2 * Math.PI * 58;
    const ring = $("#dataQualityValue");
    ring.style.strokeDasharray = `${length}`;
    ring.style.strokeDashoffset = `${length * (1 - adjustedScore / 100)}`;
    $("#dataConfidenceMethod").textContent = bi("95% CI · 正态近似", "95% CI · Normal approx.");
    renderDataAnomalies();
    renderDataConfidence(groupField, metricField);
  }

  function applyDataset(data) {
    dataset = data;
    currentAnalysis = null;
    currentDataProfile = null;
    currentAnomalies = [];
    currentIssues = [];
    setDataAnalysisSelection([]);
    selectedDataIssue = null;
    dataIssueFilter = "all";
    dataAnomalyReviews = new Map();
    if (charts.dataChart) {
      charts.dataChart.destroy();
      delete charts.dataChart;
    }
    const sourceLabel = data.source_type === "paste" ? bi("粘贴表格", "Pasted table") : bi("文件数据", "File data");
    $("#dataSourceBadge").innerHTML = `<i></i><span>${esc(data.filename)} · ${formatDataNumber(data.row_count, 0)} ${bi("行", "rows")}</span>`;
    $("#dataImportState").textContent = bi("已识别", "Ready");
    $("#datasetMeta").textContent = `${data.filename} · ${data.row_count} ${bi("行", "rows")} · ${data.columns.length} ${bi("个字段", "fields")}`;
    $("#dataParseState").innerHTML = `<span><i></i><span>${sourceLabel} · ${bi("表头与字段类型已识别", "Headers and field types detected")}</span></span>`;
    $("#dataQuestion").disabled = false;
    $("#analyzeDataButton").disabled = false;
    $("#dataAuditButton").disabled = false;
    $("#dataAuditLink").disabled = false;
    $("#dataEditor").hidden = true;
    $("#chartEmpty").hidden = false;
    $("#chartHeading").textContent = bi("等待数据与问题", "Waiting for data and a question");
    $("#downloadChartButton").disabled = true;
    $("#askDataCompanionButton").disabled = true;
    $("#renameDataAnalysisButton").disabled = true;
    $("#downloadDataButton").disabled = true;
    $("#exportIssuesButton").disabled = true;
    $("#exportCorrectedButton").disabled = false;
    $("#reanalyzeDataButton").disabled = false;
    $("#dataInsights").innerHTML = `<p>${bi("分析后生成可追溯结论。", "Findings appear after analysis.")}</p>`;
    renderDataSchema();
    populateChartFields();
    updateDataDiagnostics($("#chartX").value, $("#chartY").value);
    renderDataAssistantContext();
    loadDataAnalysisHistory();
    scheduleProactiveRefresh(700);
  }

  async function uploadDataset(file) {
    if (!file) return;
    const button = $("#datasetFile");
    setStatus(bi("正在读取数据文件", "Reading data file"), "working");
    try {
      const buffer = await file.arrayBuffer();
      const data = await api("/api/data/upload", {
        method: "POST",
        body: {
          filename: file.name,
          content_base64: arrayBufferToBase64(buffer),
        },
      });
      if (data.code === -1) throw new Error(data.error);
      applyDataset(data);
      setStatus(bi("数据已保存到 D:\\Codex", "Data saved to D:\\Codex"), "saved");
    } catch (error) {
      toast(error.message, "error");
      setStatus(bi("导入失败", "Import failed"));
    } finally {
      button.value = "";
    }
  }

  async function pasteDataset() {
    const input = $("#dataPasteInput");
    const text = input.value.trim();
    if (!text) {
      toast(bi("请先粘贴表格数据", "Paste table data first"), "error");
      input.focus();
      return;
    }
    const button = $("#parsePasteButton");
    setBusy(button, true);
    setStatus(bi("正在识别文本表格", "Reading pasted table"), "working");
    try {
      const data = await api("/api/data/paste", {
        method: "POST",
        body: { text },
      });
      if (data.code === -1) throw new Error(data.error);
      applyDataset(data);
      setStatus(bi("文本表格已识别", "Pasted table ready"), "saved");
    } catch (error) {
      toast(error.message, "error");
      setStatus(bi("表格识别失败", "Table parsing failed"));
    } finally {
      setBusy(button, false);
    }
  }

  function groupData(rows, xName, yName, aggregation) {
    const buckets = new Map();
    rows.forEach((row) => {
      const label = row[xName];
      const value = row[yName];
      if (label === null || label === "" || typeof value !== "number") return;
      if (!buckets.has(String(label))) buckets.set(String(label), []);
      buckets.get(String(label)).push(value);
    });
    return Array.from(buckets.entries()).map(([label, values]) => ({
      label,
      value: aggregation === "avg" ? values.reduce((sum, value) => sum + value, 0) / values.length : values.reduce((sum, value) => sum + value, 0),
      count: values.length,
    })).sort((a, b) => b.value - a.value).slice(0, 30);
  }

  function advancedStats(points) {
    if (points.length < 3) return { correlation: null, slope: null, intercept: null };
    const meanX = points.reduce((sum, point) => sum + point.x, 0) / points.length;
    const meanY = points.reduce((sum, point) => sum + point.y, 0) / points.length;
    const numerator = points.reduce((sum, point) => sum + (point.x - meanX) * (point.y - meanY), 0);
    const denominatorX = Math.sqrt(points.reduce((sum, point) => sum + (point.x - meanX) ** 2, 0));
    const denominatorY = Math.sqrt(points.reduce((sum, point) => sum + (point.y - meanY) ** 2, 0));
    const denominator = denominatorX * denominatorY;
    const slopeDenominator = points.reduce((sum, point) => sum + (point.x - meanX) ** 2, 0);
    return {
      correlation: denominator > 1e-12 ? numerator / denominator : null,
      slope: slopeDenominator > 1e-12 ? numerator / slopeDenominator : null,
      intercept: slopeDenominator > 1e-12 ? meanY - (numerator / slopeDenominator) * meanX : null,
    };
  }

  function advancedQuantile(values, position) {
    const ordered = [...values].sort((a, b) => a - b);
    if (!ordered.length) return 0;
    const index = (ordered.length - 1) * position;
    const lower = Math.floor(index);
    const upper = Math.ceil(index);
    const fraction = index - lower;
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction;
  }

  function buildAdvancedVisualization(type) {
    if (!dataset) return null;
    const numericFields = dataset.columns
      .filter((column) => column.type === "number")
      .map((column) => column.name);
    if (type === "heatmap") {
      const labels = numericFields.slice(0, 8);
      const matrix = labels.map((left) =>
        labels.map((right) => {
          const points = dataset.rows
            .map((row) => ({ x: Number(row[left]), y: Number(row[right]) }))
            .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y));
          if (left === right) return 1;
          return advancedStats(points).correlation;
        })
      );
      return { type, labels, matrix };
    }
    if (type === "scatter") {
      const xName = $("#chartX").value;
      const yName = $("#chartY").value;
      const points = dataset.rows
        .map((row, rowIndex) => ({
          x: Number(row[xName]),
          y: Number(row[yName]),
          row: rowIndex + 2,
        }))
        .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y))
        .slice(0, 2000);
      return { type, x: xName, y: yName, points, ...advancedStats(points) };
    }
    if (type === "box") {
      const dimension = $("#chartX").value;
      const metric = $("#chartY").value;
      const buckets = new Map();
      dataset.rows.forEach((row) => {
        const label = row[dimension];
        const value = Number(row[metric]);
        if (label === null || label === "" || !Number.isFinite(value)) return;
        const key = String(label);
        if (!buckets.has(key)) buckets.set(key, []);
        buckets.get(key).push(value);
      });
      const groups = [...buckets.entries()].map(([label, values]) => {
        const q1 = advancedQuantile(values, 0.25);
        const median = advancedQuantile(values, 0.5);
        const q3 = advancedQuantile(values, 0.75);
        const iqr = q3 - q1;
        const lowerFence = iqr > 0 ? q1 - iqr * 1.5 : Math.min(...values);
        const upperFence = iqr > 0 ? q3 + iqr * 1.5 : Math.max(...values);
        const inliers = values.filter((value) => value >= lowerFence && value <= upperFence);
        return {
          label,
          count: values.length,
          min: Math.min(...(inliers.length ? inliers : values)),
          q1,
          median,
          q3,
          max: Math.max(...(inliers.length ? inliers : values)),
          outliers: values.filter((value) => value < lowerFence || value > upperFence),
        };
      }).sort((a, b) => b.median - a.median).slice(0, 12);
      return { type, dimension, metric, groups };
    }
    return null;
  }

  function syncChartControls(type) {
    const isHeatmap = type === "heatmap";
    const isScatter = type === "scatter";
    const isBox = type === "box";
    $("#chartXField").hidden = isHeatmap;
    $("#chartYField").hidden = isHeatmap;
    $("#chartAggField").hidden = isHeatmap || isScatter || isBox;
    const xLabel = $("#chartXField > span");
    const yLabel = $("#chartYField > span");
    xLabel.textContent = isScatter ? bi("X 轴", "X axis") : bi("分类", "Dimension");
    yLabel.textContent = isScatter ? bi("Y 轴", "Y axis") : bi("数值", "Metric");
  }

  function alignChartFieldsForType(type) {
    if (!dataset) return;
    const numeric = dataset.columns.filter((column) => column.type === "number").map((column) => column.name);
    const dimensions = dataset.columns.filter((column) => column.type !== "number").map((column) => column.name);
    if (type === "scatter") {
      if (!numeric.includes($("#chartY").value)) $("#chartY").value = numeric[0] || "";
      if (!numeric.includes($("#chartX").value) || $("#chartX").value === $("#chartY").value) {
        $("#chartX").value = numeric.find((name) => name !== $("#chartY").value) || numeric[0] || "";
      }
    }
    if (type === "box" && !dimensions.includes($("#chartX").value)) {
      $("#chartX").value = dimensions[0] || "";
    }
    if (["bar", "line", "doughnut"].includes(type) && !dimensions.includes($("#chartX").value)) {
      $("#chartX").value = dimensions[0] || $("#chartX").value;
    }
  }

  function prepareAdvancedCanvas() {
    const canvas = $("#dataChart");
    const wrap = canvas.parentElement;
    const width = Math.max(360, wrap.clientWidth);
    const height = Math.max(260, wrap.clientHeight);
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    const context = canvas.getContext("2d");
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    return { context, width, height };
  }

  function heatColor(value) {
    const neutral = [244, 248, 249];
    const target = value < 0 ? [54, 104, 136] : [221, 254, 41];
    const amount = Math.min(1, Math.abs(value));
    return `rgb(${neutral.map((channel, index) => Math.round(channel + (target[index] - channel) * amount)).join(",")})`;
  }

  function drawAdvancedMessage(context, width, height, message) {
    context.fillStyle = "#65747b";
    context.font = '600 14px "Microsoft YaHei", sans-serif';
    context.textAlign = "center";
    context.fillText(message, width / 2, height / 2);
  }

  function drawHeatmap(visualization, context, width, height) {
    const labels = visualization.labels || [];
    if (labels.length < 2) {
      drawAdvancedMessage(context, width, height, bi("热力图至少需要两个数值字段", "A heatmap needs at least two numeric fields"));
      return;
    }
    const left = Math.min(132, width * 0.3);
    const top = 42;
    const right = 24;
    const bottom = 44;
    const cell = Math.max(28, Math.min(72, (width - left - right) / labels.length, (height - top - bottom) / labels.length));
    const plotWidth = cell * labels.length;
    const plotHeight = cell * labels.length;
    const startX = left + Math.max(0, (width - left - right - plotWidth) / 2);
    const startY = top;
    context.font = '11px "Microsoft YaHei", sans-serif';
    context.textBaseline = "middle";
    context.textAlign = "right";
    labels.forEach((label, index) => {
      context.fillStyle = "#5d6e77";
      context.fillText(label.slice(0, 12), startX - 8, startY + index * cell + cell / 2);
      context.save();
      context.translate(startX + index * cell + cell / 2, startY - 9);
      context.rotate(-0.32);
      context.textAlign = "center";
      context.fillText(label.slice(0, 12), 0, 0);
      context.restore();
    });
    labels.forEach((_, rowIndex) => {
      labels.forEach((__, columnIndex) => {
        const value = visualization.matrix?.[rowIndex]?.[columnIndex];
        const x = startX + columnIndex * cell;
        const y = startY + rowIndex * cell;
        context.fillStyle = Number.isFinite(value) ? heatColor(value) : "#edf1f3";
        context.fillRect(x + 1, y + 1, cell - 2, cell - 2);
        context.fillStyle = Number.isFinite(value) && Math.abs(value) > 0.56 ? "#ffffff" : "#263842";
        context.font = '700 11px "Segoe UI", sans-serif';
        context.textAlign = "center";
        context.fillText(Number.isFinite(value) ? Number(value).toFixed(2) : "—", x + cell / 2, y + cell / 2);
      });
    });
    const legendY = startY + plotHeight + 20;
    const legendWidth = Math.min(240, width - 60);
    const gradient = context.createLinearGradient(30, 0, 30 + legendWidth, 0);
    gradient.addColorStop(0, heatColor(-1));
    gradient.addColorStop(0.5, heatColor(0));
    gradient.addColorStop(1, heatColor(1));
    context.fillStyle = gradient;
    context.fillRect(30, legendY, legendWidth, 6);
    context.fillStyle = "#75838a";
    context.font = '10px "Segoe UI", sans-serif';
    context.textAlign = "left";
    context.fillText("-1", 30, legendY + 17);
    context.textAlign = "center";
    context.fillText("0", 30 + legendWidth / 2, legendY + 17);
    context.textAlign = "right";
    context.fillText("+1", 30 + legendWidth, legendY + 17);
  }

  function drawScatter(visualization, context, width, height) {
    const points = visualization.points || [];
    if (points.length < 2 || visualization.x === visualization.y) {
      drawAdvancedMessage(context, width, height, bi("散点图需要两个数值字段和至少两个有效观测", "A scatter plot needs two numeric fields and at least two valid observations"));
      return;
    }
    const left = 58;
    const top = 30;
    const right = 24;
    const bottom = 50;
    const minX = Math.min(...points.map((point) => point.x));
    const maxX = Math.max(...points.map((point) => point.x));
    const minY = Math.min(...points.map((point) => point.y));
    const maxY = Math.max(...points.map((point) => point.y));
    const spanX = maxX - minX || 1;
    const spanY = maxY - minY || 1;
    const mapX = (value) => left + ((value - minX) / spanX) * (width - left - right);
    const mapY = (value) => height - bottom - ((value - minY) / spanY) * (height - top - bottom);
    context.strokeStyle = "rgba(17,20,21,.08)";
    context.lineWidth = 1;
    for (let index = 0; index <= 4; index += 1) {
      const x = left + ((width - left - right) * index) / 4;
      const y = top + ((height - top - bottom) * index) / 4;
      context.beginPath(); context.moveTo(x, top); context.lineTo(x, height - bottom); context.stroke();
      context.beginPath(); context.moveTo(left, y); context.lineTo(width - right, y); context.stroke();
    }
    context.fillStyle = "rgba(76,140,180,.58)";
    points.forEach((point) => {
      context.beginPath();
      context.arc(mapX(point.x), mapY(point.y), 3.2, 0, Math.PI * 2);
      context.fill();
    });
    if (Number.isFinite(visualization.slope) && Number.isFinite(visualization.intercept)) {
      const startY = visualization.slope * minX + visualization.intercept;
      const endY = visualization.slope * maxX + visualization.intercept;
      context.strokeStyle = "#1f333c";
      context.lineWidth = 2;
      context.beginPath();
      context.moveTo(mapX(minX), mapY(startY));
      context.lineTo(mapX(maxX), mapY(endY));
      context.stroke();
    }
    context.fillStyle = "#60727a";
    context.font = '11px "Microsoft YaHei", sans-serif';
    context.textAlign = "center";
    context.fillText(visualization.x, left + (width - left - right) / 2, height - 14);
    context.save();
    context.translate(16, top + (height - top - bottom) / 2);
    context.rotate(-Math.PI / 2);
    context.fillText(visualization.y, 0, 0);
    context.restore();
    context.textAlign = "right";
    context.fillText(`r = ${Number(visualization.correlation).toFixed(3)}`, width - right, 17);
  }

  function drawBoxPlot(visualization, context, width, height) {
    const groups = visualization.groups || [];
    if (!groups.length) {
      drawAdvancedMessage(context, width, height, bi("当前分组无法生成箱线图", "No groups are available for a box plot"));
      return;
    }
    const left = 54;
    const top = 30;
    const right = 22;
    const bottom = 54;
    const values = groups.flatMap((group) => [group.min, group.max, ...(group.outliers || [])]);
    const minValue = Math.min(...values);
    const maxValue = Math.max(...values);
    const span = maxValue - minValue || 1;
    const mapY = (value) => height - bottom - ((value - minValue) / span) * (height - top - bottom);
    context.strokeStyle = "rgba(17,20,21,.08)";
    for (let index = 0; index <= 4; index += 1) {
      const y = top + ((height - top - bottom) * index) / 4;
      context.beginPath(); context.moveTo(left, y); context.lineTo(width - right, y); context.stroke();
    }
    const lane = (width - left - right) / groups.length;
    groups.forEach((group, index) => {
      const center = left + lane * (index + 0.5);
      const boxWidth = Math.min(44, lane * 0.48);
      context.strokeStyle = "#315d75";
      context.lineWidth = 1.5;
      context.beginPath(); context.moveTo(center, mapY(group.min)); context.lineTo(center, mapY(group.max)); context.stroke();
      context.beginPath(); context.moveTo(center - boxWidth / 2, mapY(group.min)); context.lineTo(center + boxWidth / 2, mapY(group.min)); context.stroke();
      context.beginPath(); context.moveTo(center - boxWidth / 2, mapY(group.max)); context.lineTo(center + boxWidth / 2, mapY(group.max)); context.stroke();
      context.fillStyle = "rgba(130,174,213,.34)";
      context.fillRect(center - boxWidth / 2, mapY(group.q3), boxWidth, Math.max(1, mapY(group.q1) - mapY(group.q3)));
      context.strokeRect(center - boxWidth / 2, mapY(group.q3), boxWidth, Math.max(1, mapY(group.q1) - mapY(group.q3)));
      context.strokeStyle = "#d8ff24";
      context.lineWidth = 3;
      context.beginPath(); context.moveTo(center - boxWidth / 2, mapY(group.median)); context.lineTo(center + boxWidth / 2, mapY(group.median)); context.stroke();
      context.fillStyle = "#1f333c";
      (group.outliers || []).slice(0, 20).forEach((value) => {
        context.beginPath(); context.arc(center, mapY(value), 2.5, 0, Math.PI * 2); context.fill();
      });
      context.fillStyle = "#60727a";
      context.font = '10px "Microsoft YaHei", sans-serif';
      context.textAlign = "center";
      context.fillText(String(group.label).slice(0, 9), center, height - 26);
    });
    context.textAlign = "left";
    context.font = '11px "Microsoft YaHei", sans-serif';
    context.fillText(visualization.metric, left, 17);
  }

  function renderAdvancedChart(type) {
    const visualization = buildAdvancedVisualization(type);
    currentAnalysis.visualization = visualization;
    const { context, width, height } = prepareAdvancedCanvas();
    if (type === "heatmap") drawHeatmap(visualization || {}, context, width, height);
    if (type === "scatter") drawScatter(visualization || {}, context, width, height);
    if (type === "box") drawBoxPlot(visualization || {}, context, width, height);
  }

  function populateChartFields() {
    if (!dataset) return;
    const numeric = dataset.columns.filter((column) => column.type === "number");
    const dimensions = dataset.columns.filter((column) => column.type !== "number");
    $("#chartX").innerHTML = [...dimensions, ...numeric]
      .map((column) => `<option>${esc(column.name)}</option>`)
      .join("");
    $("#chartY").innerHTML = numeric.map((column) => `<option>${esc(column.name)}</option>`).join("");
    $("#chartHeading").textContent = currentAnalysis?.spec?.title || bi("图表会在这里生成", "Your chart appears here");
  }

  async function analyzeDataset() {
    if (!dataset) {
      toast(bi("请先导入数据", "Import a dataset first"), "error");
      return;
    }
    const question = $("#dataQuestion").value.trim();
    if (!question) {
      toast(bi("请输入分析问题", "Enter a question"), "error");
      return;
    }
    const button = $("#analyzeDataButton");
    setBusy(button, true);
    setStatus(bi("正在分析数据", "Analyzing data"), "working");
    try {
      const data = await api("/api/data/analyze", {
        method: "POST",
        body: {
          dataset_id: dataset.dataset_id,
          question,
          lang: lang(),
          quality: {
            ...(currentDataProfile || {}),
            issue_count: currentIssues.length,
          },
        },
      });
      if (data.code === -1) throw new Error(data.error);
      currentAnalysis = {
        ...data,
        question,
        chartType: data.spec.type,
        x: data.spec.x,
        y: data.spec.y,
        aggregation: data.spec.aggregation,
        title: data.spec.title,
        points: data.points,
        visualization: data.visualization,
        analysis_id: data.analysis_id || "",
        analysis_label: data.analysis_label || "",
      };
      if (data.analysis) {
        setDataAnalysisSelection([data.analysis]);
        await loadDataAnalysisHistory();
      }
      $("#dataEditor").hidden = false;
      populateChartFields();
      $("#chartType").value = preferredDataChart || currentAnalysis.chartType;
      $("#chartX").value = currentAnalysis.x;
      $("#chartY").value = currentAnalysis.y;
      $("#chartAgg").value = currentAnalysis.aggregation;
      syncChartControls(currentAnalysis.chartType);
      alignChartFieldsForType(currentAnalysis.chartType);
      $("#chartTitle").value = currentAnalysis.title;
      $("#chartHeading").textContent = currentAnalysis.title;
      $("#dataInsights").innerHTML = `
        <p class="muted-line">${esc(data.summary)}</p>
        ${data.insights.map((item) => `<div class="insight-item">${esc(item)}</div>`).join("")}
        <div class="insight-item">${bi(
          `来源：${data.row_count} 行原始记录 · ${data.analysis_source === "ai" ? "模型总结" : "本地计算"}`,
          `Source: ${data.row_count} original rows · ${data.analysis_source === "ai" ? "Model summary" : "Local calculation"}`
        )}</div>`;
      $("#downloadChartButton").disabled = false;
      $("#downloadDataButton").disabled = false;
      $("#askDataCompanionButton").disabled = !currentAnalysis.analysis_id;
      $("#renameDataAnalysisButton").disabled = !currentAnalysis.analysis_id;
      renderDataChart();
      updateDataDiagnostics(currentAnalysis.x, currentAnalysis.y);
      addEvent(
        "data",
        "data_analysis",
        {
          dataset_id: dataset.dataset_id,
          title: question,
          rows: data.row_count,
          chart_type: data.spec.type,
          summary: data.summary,
          quality_score: currentDataProfile?.score,
          issue_count: currentIssues.length,
        },
        bi("数据分析", "Data analysis"),
        question
      );
      setStatus(bi("图表已生成并保存", "Chart generated and saved"), "saved");
    } catch (error) {
      toast(error.message, "error");
      setStatus(bi("分析失败", "Analysis failed"));
    } finally {
      setBusy(button, false);
    }
  }

  function renderDataChart() {
    if (!dataset || !currentAnalysis) return;
    const canvas = $("#dataChart");
    if (charts.dataChart) charts.dataChart.destroy();
    charts.dataChart = null;
    const type = $("#chartType").value || "bar";
    syncChartControls(type);
    currentAnalysis.chartType = type;
    currentAnalysis.x = $("#chartX").value;
    currentAnalysis.y = $("#chartY").value;
    $("#chartEmpty").hidden = true;
    if (["heatmap", "scatter", "box"].includes(type)) {
      renderAdvancedChart(type);
      updateDataDiagnostics(currentAnalysis.x, currentAnalysis.y);
      return;
    }
    if (typeof Chart === "undefined") return;
    const aggregation = $("#chartAgg").value || "sum";
    const metricField = $("#chartY").value;
    const metricSuffix = dataMetricUnit(metricField);
    const points = groupData(dataset.rows, $("#chartX").value, metricField, aggregation);
    currentAnalysis.points = points;
    const title = $("#chartTitle").value.trim();
    $("#chartHeading").textContent = title || bi("数据图表", "Data chart");
    $("#chartEmpty").hidden = true;
    const palette = ["#82AED5", "#000000", "#a8c4dc", "#c7d9e8", "#dddfde", "#b7cbd9"];
    const outlierLabels = new Set(
      dataOutlierProfile(metricField).outliers
        .map((item) => String(dataset.rows[item.rowIndex]?.[$("#chartX").value] ?? ""))
        .filter(Boolean)
    );
    const pointColors = points.map((point, index) =>
      outlierLabels.has(String(point.label)) ? "#ddfe29" : palette[index % palette.length]
    );
    charts.dataChart = new Chart(canvas, {
      type,
      data: {
        labels: points.map((point) => point.label),
        datasets: [{
          label: metricField,
          data: points.map((point) => point.value),
          backgroundColor: type === "line" ? "rgba(130,174,213,.13)" : pointColors,
          borderColor: "#5E88AA",
          borderWidth: type === "line" ? 2 : 0,
          fill: type === "line",
          tension: 0.36,
          pointRadius: type === "line" ? 4 : undefined,
          pointBackgroundColor: type === "line" ? pointColors : undefined,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 650, easing: "easeOutQuart" },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (context) => `${metricField}: ${formatDataNumber(context.parsed.y ?? context.parsed)}${metricSuffix}`,
            },
          },
        },
        scales: type === "doughnut" ? {} : {
          x: { grid: { display: false }, ticks: { color: "#6e777b", font: { size: 12, weight: 500 } } },
          y: { beginAtZero: true, grid: { color: "rgba(17,20,21,.07)" }, ticks: { color: "#6e777b", font: { size: 12, weight: 500 }, callback: (value) => `${formatDataNumber(value)}${metricSuffix}` } },
        },
      },
    });
    updateDataDiagnostics($("#chartX").value, $("#chartY").value);
  }

  function downloadChart() {
    const canvas = $("#dataChart");
    if (!canvas) return;
    const link = document.createElement("a");
    link.href = charts.dataChart
      ? charts.dataChart.toBase64Image("image/png", 1)
      : canvas.toDataURL("image/png", 1);
    link.download = "data_chart.png";
    link.click();
  }

  function renderDataIssueDetail(issue) {
    const detail = $("#dataAnomalyDetail");
    if (!detail || !issue || !dataset) return;
    selectedDataIssue = issue;
    const row = dataset.rows[issue.rowIndex] || {};
    const key = dataIssueKey(issue);
    const review = dataAnomalyReviews.get(key);
    const editable = issue.type !== "duplicate";
    const actionLabel = issue.type === "missing" ? bi("补充", "Fill") : bi("修改", "Update");
    detail.hidden = false;
    detail.innerHTML = `
      <div class="data-anomaly-detail-head">
        <strong>${bi(`源表第 ${issue.rowIndex + 2} 行`, `Source row ${issue.rowIndex + 2}`)}</strong>
        <span>${esc(dataIssueLabel(issue.type))}${review ? ` · ${esc(review.label)}` : ""}</span>
      </div>
      <div class="data-anomaly-fields">
        ${dataset.columns.map((column) => `<span><b>${esc(column.name)}</b>${esc(row[column.name] ?? "—")}</span>`).join("")}
      </div>
      ${editable ? `
        <div class="data-correction-editor">
          <label>${bi("修正值", "Corrected value")}<input id="dataCorrectionValue" value="${esc(issue.value ?? "")}" placeholder="${esc(issue.field || "")}"></label>
          <button class="data-issue-apply" type="button" data-correction-action="replace">${actionLabel}</button>
          <div class="data-correction-actions">
            <button type="button" data-correction-action="ai"><svg aria-hidden="true"><use href="#icon-spark"></use></svg>${bi("AI 校正", "AI correction")}</button>
            <button type="button" data-correction-action="delete">${bi("剔除整行", "Delete row")}</button>
            <button type="button" data-correction-action="keep">${bi("保留", "Keep")}</button>
          </div>
        </div>` : `
        <div class="data-correction-editor">
          <div class="data-correction-actions">
            <button type="button" data-correction-action="ai"><svg aria-hidden="true"><use href="#icon-spark"></use></svg>${bi("AI 校正", "AI correction")}</button>
            <button type="button" data-correction-action="delete">${bi("剔除整行", "Delete row")}</button>
            <button type="button" data-correction-action="keep">${bi("保留", "Keep")}</button>
          </div>
        </div>`}`;
    detail.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function applyCorrectedDataset(updated) {
    if (!updated || !Array.isArray(updated.rows)) return;
    const previousAnalysis = currentAnalysis ? { ...currentAnalysis } : null;
    const previousX = previousAnalysis?.x || $("#chartX").value;
    const previousY = previousAnalysis?.y || $("#chartY").value;
    dataset = {
      ...dataset,
      ...updated,
      columns: updated.columns || [],
      rows: updated.rows || [],
      row_count: Number(updated.row_count ?? updated.rows.length),
    };
    dataAnomalyReviews = new Map();
    selectedDataIssue = null;
    $("#dataAnomalyDetail").hidden = true;
    $("#dataSourceBadge").innerHTML = `<i></i><span>${esc(dataset.filename)} · ${formatDataNumber(dataset.row_count, 0)} ${bi("行", "rows")}</span>`;
    $("#datasetMeta").textContent = `${dataset.filename} · ${dataset.row_count} ${bi("行", "rows")} · ${dataset.columns.length} ${bi("个字段", "fields")}`;
    renderDataSchema();
    populateChartFields();
    if ([...$("#chartX").options].some((option) => option.value === previousX)) $("#chartX").value = previousX;
    if ([...$("#chartY").options].some((option) => option.value === previousY)) $("#chartY").value = previousY;
    if (previousAnalysis) {
      currentAnalysis.x = $("#chartX").value;
      currentAnalysis.y = $("#chartY").value;
      renderDataChart();
    } else {
      updateDataDiagnostics($("#chartX").value, $("#chartY").value);
    }
  }

  async function correctDataIssue(action, button = null) {
    if (!dataset || !selectedDataIssue) return;
    const issue = selectedDataIssue;
    const key = dataIssueKey(issue);
    if (action === "keep") {
      dataAnomalyReviews.set(key, { action: "keep", label: bi("已保留", "Kept") });
      $("#dataMetricOutliers").textContent = formatDataNumber(unresolvedDataIssues().length, 0);
      renderDataAnomalies();
      renderDataIssueDetail(issue);
      setStatus(bi("已保留该行", "Row kept"), "saved");
      return;
    }
    if (!issue.field && action === "replace") {
      toast(bi("整行问题请使用 AI 校正、剔除或保留", "Use AI correction, delete, or keep for a whole-row issue"), "error");
      return;
    }
    if (action === "delete" && !window.confirm(bi(`确认剔除源表第 ${issue.rowIndex + 2} 行？`, `Delete source row ${issue.rowIndex + 2}?`))) {
      return;
    }
    const value = action === "replace" ? $("#dataCorrectionValue")?.value.trim() ?? "" : "";
    if (action === "replace" && value === "") {
      toast(bi("请输入修正值", "Enter a corrected value"), "error");
      $("#dataCorrectionValue")?.focus();
      return;
    }
    setBusy(button, true);
    setStatus(action === "ai" ? bi("正在计算合理修正值", "Calculating a correction") : bi("正在更新数据", "Updating data"), "working");
    try {
      const result = await api("/api/data/correct", {
        method: "POST",
        body: {
          dataset_id: dataset.dataset_id,
          row_index: issue.rowIndex,
          field: issue.field,
          issue_type: issue.type,
          action,
          value,
          lang: lang(),
        },
      });
      if (result.code === -1) throw new Error(result.error);
      applyCorrectedDataset(result.dataset);
      const method = result.correction?.method;
      setStatus(
        action === "ai"
          ? bi(`AI 已应用${method ? `：${method}` : "修正"}`, `AI correction applied${method ? `: ${method}` : ""}`)
          : bi("数据已修正", "Data corrected"),
        "saved"
      );
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  async function downloadDataExport(kind, formatOverride = "") {
    if (!dataset) return;
    const format = formatOverride || $("#dataExportFormat").value || "xlsx";
    const endpoint = format === "csv" ? "/api/data/export/csv" : "/api/data/export/xlsx";
    const response = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        dataset_id: dataset.dataset_id,
        export_kind: kind,
        question: currentAnalysis?.question || "",
        summary: currentAnalysis?.summary || "",
        insights: currentAnalysis?.insights || [],
        quality: currentDataProfile,
        anomalies: currentIssues,
        issues: currentIssues.map((issue) => ({
          ...issue,
          resolution: dataAnomalyReviews.get(dataIssueKey(issue))?.label || bi("待处理", "Open"),
        })),
      }),
    });
    if (!response.ok) {
      toast(await response.text(), "error");
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    const suffix = kind === "issues" ? "issues" : kind === "corrected" ? "corrected" : "analysis";
    link.download = `cognitive_data_${suffix}.${format}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  function downloadDatasetXlsx() {
    downloadDataExport("report", "xlsx");
  }

  function bindData() {
    $("#datasetFile").addEventListener("change", (event) => uploadDataset(event.target.files[0]));
    $("#parsePasteButton").addEventListener("click", pasteDataset);
    $("#analyzeDataButton").addEventListener("click", analyzeDataset);
    $("#downloadChartButton").addEventListener("click", downloadChart);
    $("#askDataCompanionButton").addEventListener("click", () => {
      const analysis = currentAnalysis?.analysis || dataAnalysisSelection[0];
      if (analysis?.id) openAnalysisWithPilo(analysis);
    });
    $("#renameDataAnalysisButton").addEventListener("click", () => {
      if (currentAnalysis?.analysis_id) renameDataAnalysis(currentAnalysis.analysis_id);
    });
    $("#compareDataAnalysesButton").addEventListener("click", compareSelectedDataAnalyses);
    $("#refreshDataAnalysisHistoryButton").addEventListener("click", loadDataAnalysisHistory);
    $("#dataAnalysisHistory").addEventListener("change", (event) => {
      const selectBox = event.target.closest("[data-select-data-analysis]");
      if (!selectBox) return;
      toggleDataAnalysisSelection(
        selectBox.dataset.selectDataAnalysis,
        selectBox.checked
      );
    });
    $("#dataAnalysisHistory").addEventListener("click", (event) => {
      const chatButton = event.target.closest("[data-chat-data-analysis]");
      if (chatButton) {
        const analysis = dataAnalysisHistory.find((item) => item.id === chatButton.dataset.chatDataAnalysis);
        if (analysis) openAnalysisWithPilo(analysis);
        return;
      }
      const renameButton = event.target.closest("[data-rename-data-analysis]");
      if (renameButton) renameDataAnalysis(renameButton.dataset.renameDataAnalysis);
    });
    document.addEventListener("click", (event) => {
      if (!event.target.closest("[data-clear-data-context]")) return;
      setDataAnalysisSelection([]);
      renderDataAnalysisHistory();
    });
    $("#downloadDataButton").addEventListener("click", downloadDatasetXlsx);
    $$("[data-data-source]").forEach((button) => {
      button.addEventListener("click", () => {
        dataSourceMode = button.dataset.dataSource;
        $$("[data-data-source]").forEach((item) => item.classList.toggle("is-active", item === button));
        $("#dataPastePane").hidden = dataSourceMode !== "paste";
        $("#dataFilePane").hidden = dataSourceMode !== "file";
        if (dataSourceMode === "paste") $("#dataPasteInput").focus();
      });
    });
    $$("[data-data-question]").forEach((button) => {
      button.addEventListener("click", () => {
        $("#dataQuestion").value = button.dataset.dataQuestion;
        $("#dataQuestion").focus();
      });
    });
    const focusAudit = () => {
      if (!dataset) return;
      $(".data-lower-grid").scrollIntoView({ behavior: "smooth", block: "start" });
      $(".data-anomaly-card").classList.add("is-highlighted");
      setTimeout(() => $(".data-anomaly-card").classList.remove("is-highlighted"), 1400);
    };
    $("#dataAuditButton").addEventListener("click", focusAudit);
    $("#dataAuditLink").addEventListener("click", focusAudit);
    $("#dataAnomalyRows").addEventListener("click", (event) => {
      const button = event.target.closest("[data-issue-key]");
      if (!button || !dataset) return;
      const issue = currentIssues.find((item) => dataIssueKey(item) === button.dataset.issueKey);
      if (issue) renderDataIssueDetail(issue);
    });
    $("#dataAnomalyDetail").addEventListener("click", (event) => {
      const button = event.target.closest("[data-correction-action]");
      if (!button) return;
      correctDataIssue(button.dataset.correctionAction, button);
    });
    $$("[data-issue-filter]").forEach((button) => {
      button.addEventListener("click", () => {
        dataIssueFilter = button.dataset.issueFilter;
        selectedDataIssue = null;
        $("#dataAnomalyDetail").hidden = true;
        renderDataAnomalies();
      });
    });
    $("#exportIssuesButton").addEventListener("click", () => downloadDataExport("issues"));
    $("#exportCorrectedButton").addEventListener("click", () => downloadDataExport("corrected"));
    $("#reanalyzeDataButton").addEventListener("click", analyzeDataset);
    $("#chartType").addEventListener("change", () => {
      alignChartFieldsForType($("#chartType").value);
      renderDataChart();
    });
    ["chartX", "chartY", "chartAgg"].forEach((id) => {
      $(`#${id}`).addEventListener("change", renderDataChart);
    });
    $("#chartTitle").addEventListener("input", () => {
      $("#chartHeading").textContent = $("#chartTitle").value || bi("数据图表", "Data chart");
    });
    $("#openEvidenceButton").addEventListener("click", openEvidence);
  }

  // EVIDENCE COURT
  function updateEvidenceProfileNote() {
    const profile = profileData();
    $("#evidenceProfileNote").textContent = profile.profession
      ? bi(`按“${profile.profession}”推荐案件`, `Cases recommended for ${profile.profession}`)
      : bi("完善个人信息后可获得更相关的案件", "Add a profession for more relevant cases");
  }

  async function openEvidence() {
    $("#evidenceOverlay").hidden = false;
    await startEvidenceRun();
  }

  function renderEvidenceProgress() {
    if (!evidenceRun) return;
    $("#evidenceRound").textContent = `${evidenceRun.index + 1} / ${evidenceRun.total}`;
    $("#evidenceScore").textContent = String(evidenceRun.score).padStart(3, "0");
    $("#evidenceStreak").textContent = `×${evidenceRun.streak}`;
    $("#evidenceProgress").innerHTML = evidenceRun.cases.map((_, index) => {
      const complete = index < evidenceRun.index || (index === evidenceRun.index && evidenceDone);
      const current = index === evidenceRun.index && !evidenceDone;
      return `<i class="${complete ? "is-complete" : current ? "is-current" : ""}"></i>`;
    }).join("");
  }

  function renderEvidenceCase() {
    if (!evidenceRun?.cases?.length) return;
    evidenceCase = evidenceRun.cases[evidenceRun.index];
    evidenceSelected = "";
    evidenceFocus = 3;
    evidenceDone = false;
    [".claim-card", ".evidence-board-head", ".evidence-cards", ".game-actions"].forEach((selector) => {
      const element = $(selector);
      if (element) element.hidden = false;
    });
    $("#evidenceSummary").hidden = true;
    $("#evidenceResult").hidden = true;
    $("#evidenceResult").className = "game-result";
    $("#submitEvidenceButton").hidden = false;
    $("#submitEvidenceButton").disabled = true;
    $("#nextEvidenceButton").hidden = true;
    $("#evidenceFocus").textContent = "3";
    $(".evidence-focus span").textContent = bi("专注值", "Focus");
    $("#evidenceDomain").textContent = evidenceCase.domain;
    $("#evidenceTitle").textContent = evidenceCase.title;
    $("#evidenceContext").textContent = evidenceCase.context;
    $("#evidenceClaim").textContent = evidenceCase.claim;
    $("#evidenceBoardHint").textContent = bi(
      "每关最多试错 3 次，找出真正改变结论的线索",
      "Up to three attempts per case. Find the clue that changes the conclusion."
    );
    $("#evidenceCards").innerHTML = evidenceCase.evidence.map((item, index) => `
      <button class="evidence-card" type="button" data-evidence="${esc(item.id)}" aria-pressed="false">
        <span class="evidence-card__meta">
          <b>${String.fromCharCode(65 + index)}</b>
          <small>${bi("调查线索", "Exhibit")}</small>
        </span>
        <strong>${esc(item.text)}</strong>
        <span class="evidence-card__pick">${bi("标记为关键证据", "Flag as key evidence")}</span>
      </button>`).join("");
    $$("[data-evidence]").forEach((button) => {
      button.addEventListener("click", () => {
        if (evidenceDone || button.classList.contains("is-used")) return;
        evidenceSelected = button.dataset.evidence;
        $$("[data-evidence]").forEach((item) => {
          const active = item === button;
          item.classList.toggle("is-selected", active);
          item.setAttribute("aria-pressed", active ? "true" : "false");
          const label = item.querySelector(".evidence-card__pick");
          if (label) {
            label.textContent = active
              ? bi("已标记，准备提交", "Flagged, ready to present")
              : bi("标记为关键证据", "Flag as key evidence");
          }
        });
        $("#submitEvidenceButton").disabled = false;
      });
    });
    renderEvidenceProgress();
    setStatus(bi(`第 ${evidenceRun.index + 1} 关已就绪`, `Case ${evidenceRun.index + 1} ready`));
  }

  async function startEvidenceRun() {
    evidenceRun = null;
    evidenceCase = null;
    $("#evidenceSummary").hidden = true;
    $("#evidenceResult").hidden = true;
    $("#evidenceCards").innerHTML = "";
    $("#submitEvidenceButton").disabled = true;
    $("#nextEvidenceButton").hidden = true;
    setStatus(bi("正在准备三关调查", "Preparing a three-case set"), "working");
    try {
      const data = await api("/api/evidence/start", {
        method: "POST",
        body: { profile: profileData(), lang: lang(), count: 3 },
      });
      const cases = Array.isArray(data.cases) && data.cases.length ? data.cases : [data.case];
      evidenceRun = {
        cases,
        total: cases.length,
        index: 0,
        score: 0,
        hits: 0,
        streak: 0,
        bestStreak: 0,
        results: [],
      };
      renderEvidenceCase();
    } catch (error) {
      toast(error.message, "error");
      closeEvidence();
    }
  }

  async function submitEvidence() {
    if (!evidenceCase || !evidenceRun || evidenceDone) return;
    if (!evidenceSelected) {
      toast(bi("先标记一条调查线索", "Flag one exhibit first"), "error");
      return;
    }
    const button = $("#submitEvidenceButton");
    setBusy(button, true);
    try {
      const data = await api("/api/evidence/check", {
        method: "POST",
        body: { case_id: evidenceCase.id, card_id: evidenceSelected, lang: lang() },
      });
      if (data.code === -1) throw new Error(data.error);
      if (data.correct) {
        evidenceDone = true;
        evidenceRun.hits += 1;
        evidenceRun.streak += 1;
        evidenceRun.bestStreak = Math.max(evidenceRun.bestStreak, evidenceRun.streak);
        const points = 100 + evidenceFocus * 20 + evidenceRun.streak * 25;
        evidenceRun.score += points;
        evidenceRun.results.push({ correct: true, case_id: evidenceCase.id });
        $("#evidenceResult").hidden = false;
        $("#evidenceResult").className = "game-result is-correct";
        $("#evidenceResult").innerHTML = `
          <div class="game-result-head"><strong>${bi("判断成立", "Decision upheld")}</strong><span>+${points}</span></div>
          <p>${esc(data.explanation)}</p>
          <div class="game-result-action"><span>${bi("下一步", "Next move")}</span>${esc(data.action)}</div>`;
        $("#submitEvidenceButton").hidden = true;
        $("#nextEvidenceButton").hidden = false;
        $("#nextEvidenceButton").textContent = evidenceRun.index < evidenceRun.total - 1
          ? bi(`进入第 ${evidenceRun.index + 2} 关`, `Open case ${evidenceRun.index + 2}`)
          : bi("查看本局结果", "View run results");
        const confirmedCard = $("#evidenceCards").querySelector(`[data-evidence="${CSS.escape(evidenceSelected)}"]`);
        confirmedCard?.classList.add("is-used", "is-answer");
        confirmedCard?.setAttribute("disabled", "");
        const confirmedLabel = confirmedCard?.querySelector(".evidence-card__pick");
        if (confirmedLabel) confirmedLabel.textContent = bi("已确认关键证据", "Confirmed key exhibit");
        const shell = $(".evidence-shell");
        shell.classList.remove("is-impact");
        void shell.offsetWidth;
        shell.classList.add("is-impact");
        celebrate(85);
        addEvent(
          "evidence",
          "evidence_solved",
          { case_id: evidenceCase.id, focus_left: evidenceFocus, points, score: evidenceRun.score, explanation: data.explanation },
          bi("证据局", "Evidence Court"),
          evidenceCase.title
        );
        renderEvidenceProgress();
        setStatus(bi(`判断成立，获得 ${points} 分`, `Decision upheld, +${points}`), "saved");
      } else {
        evidenceRun.streak = 0;
        evidenceFocus -= 1;
        evidenceRun.score = Math.max(0, evidenceRun.score - 20);
        $("#evidenceFocus").textContent = String(evidenceFocus);
        const selected = $("#evidenceCards").querySelector(`[data-evidence="${CSS.escape(evidenceSelected)}"]`);
        selected?.classList.remove("is-selected");
        selected?.classList.add("is-used");
        selected?.setAttribute("aria-pressed", "false");
        selected?.setAttribute("disabled", "");
        const selectedLabel = selected?.querySelector(".evidence-card__pick");
        if (selectedLabel) selectedLabel.textContent = bi("此线索已排除", "Exhibit ruled out");
        evidenceSelected = "";
        $("#submitEvidenceButton").disabled = true;
        $("#evidenceResult").hidden = false;
        $("#evidenceResult").className = "game-result is-wrong";
        if (evidenceFocus <= 0) {
          const correct = evidenceCase.evidence.find((item) => item.id === data.correct_card);
          evidenceDone = true;
          evidenceRun.results.push({ correct: false, case_id: evidenceCase.id });
          $("#evidenceCards").querySelector(`[data-evidence="${CSS.escape(data.correct_card)}"]`)?.classList.add("is-answer");
          $("#evidenceResult").innerHTML = `
            <div class="game-result-head"><strong>${bi("专注值已耗尽", "Focus exhausted")}</strong><span>−20</span></div>
            <p>${bi("关键线索是", "The key exhibit was")}“${esc(correct?.text || "")}”。<br>${esc(data.explanation)}</p>
            <div class="game-result-action"><span>${bi("下一步", "Next move")}</span>${esc(data.action)}</div>`;
          $("#submitEvidenceButton").hidden = true;
          $("#nextEvidenceButton").hidden = false;
          $("#nextEvidenceButton").textContent = evidenceRun.index < evidenceRun.total - 1
            ? bi(`进入第 ${evidenceRun.index + 2} 关`, `Open case ${evidenceRun.index + 2}`)
            : bi("查看本局结果", "View run results");
          setStatus(bi("本关结束，查看关键线索", "Case closed. Review the key exhibit."), "error");
        } else {
          $("#evidenceResult").innerHTML = `
            <div class="game-result-head"><strong>${bi("线索不够决定性", "Not decisive")}</strong><span>−20 · ${bi("连击中断", "Streak broken")}</span></div>
            <p>${bi(`还剩 ${evidenceFocus} 点专注。再找一条更直接改变结论的证据。`, `${evidenceFocus} focus left. Find evidence that directly changes the conclusion.`)}</p>`;
          setStatus(bi(`判断未成立，还剩 ${evidenceFocus} 点专注`, `Decision not upheld. ${evidenceFocus} focus left.`), "error");
        }
      }
      renderEvidenceProgress();
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function continueEvidenceRun() {
    if (!evidenceRun || !evidenceDone) return;
    if (evidenceRun.index < evidenceRun.total - 1) {
      evidenceRun.index += 1;
      renderEvidenceCase();
      return;
    }
    showEvidenceSummary();
  }

  function showEvidenceSummary() {
    if (!evidenceRun) return;
    [".claim-card", ".evidence-board-head", ".evidence-cards", ".game-actions"].forEach((selector) => {
      const element = $(selector);
      if (element) element.hidden = true;
    });
    $("#evidenceResult").hidden = true;
    $("#evidenceSummary").hidden = false;
    $("#evidenceFocus").textContent = "✓";
    $(".evidence-focus span").textContent = bi("本局完成", "Run complete");
    const { score, hits, bestStreak, total } = evidenceRun;
    const title = score >= 450
      ? bi("证据链大师", "Evidence chain master")
      : score >= 300
        ? bi("逻辑侦破者", "Logic investigator")
        : score >= 150
          ? bi("线索审查员", "Exhibit reviewer")
          : bi("继续调查", "Keep investigating");
    $("#evidenceSummaryTitle").textContent = title;
    $("#evidenceSummaryText").textContent = hits === total
      ? bi("三宗案件全部识破。你准确抓住了那些真正改变结论的信息。", "All three decisions held. You found the facts that genuinely changed each conclusion.")
      : bi(`你完成了 ${total} 宗案件的审查，正确判断 ${hits} 宗。回看被忽略的决定性线索，再开一局。`, `You reviewed ${total} cases and upheld ${hits}. Review the decisive clues you missed, then play again.`);
    $("#evidenceSummaryScore").textContent = String(score);
    $("#evidenceSummaryHits").textContent = `${hits} / ${total}`;
    $("#evidenceSummaryStreak").textContent = `×${bestStreak}`;
    addEvent(
      "evidence",
      "evidence_run",
      { score, hits, total, best_streak: bestStreak, results: evidenceRun.results },
      bi("证据局 · 连续调查", "Evidence Court · Case set"),
      bi(`${hits}/${total} 宗判断成立，得分 ${score}`, `${hits}/${total} decisions upheld, score ${score}`)
    );
    setStatus(bi("本局调查完成", "Investigation complete"), "saved");
    renderEvidenceProgress();
  }

  function bindEvidence() {
    $("#submitEvidenceButton").addEventListener("click", submitEvidence);
    $("#nextEvidenceButton").addEventListener("click", continueEvidenceRun);
    $("#restartEvidenceButton").addEventListener("click", startEvidenceRun);
    $$("[data-close-game]").forEach((element) => element.addEventListener("click", closeEvidence));
  }

  function closeEvidence() {
    $("#evidenceOverlay").hidden = true;
    evidenceCase = null;
    evidenceRun = null;
    evidenceSelected = "";
    evidenceDone = false;
    $("#evidenceSummary").hidden = true;
    $("#evidenceResult").hidden = true;
  }

  // PLAN
  const PLAN_TONES = ["blue", "fog", "paper", "mint"];

  function planToneFor(seed) {
    const text = String(seed || "");
    const value = [...text].reduce((sum, char) => sum + char.charCodeAt(0), 0);
    return PLAN_TONES[value % PLAN_TONES.length];
  }

  function planDaysUntil(due) {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const deadline = new Date(`${due}T18:00:00`);
    return Math.max(1, Math.ceil((deadline - today) / 86400000));
  }

  function planTaskDates(due, count) {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const deadline = new Date(`${due}T18:00:00`);
    const total = Math.max(1, Math.ceil((deadline - today) / 86400000));
    return Array.from({ length: count }, (_, index) => {
      const date = new Date(today);
      date.setDate(date.getDate() + Math.max(1, Math.round(total * ((index + 1) / count))));
      return dateInputValue(date > deadline ? deadline : date);
    });
  }

  function adaptiveStageTitles(title, output) {
    const text = `${title} ${output}`.toLowerCase();
    if (/面试|求职|interview/.test(text)) {
      return bi(
        ["梳理岗位与考察点", "准备可验证的案例", "完成模拟追问", "修正薄弱回答", "最终演练", "归档回答模板"],
        ["Clarify the role", "Prepare evidence", "Rehearse follow-ups", "Fix weak answers", "Final rehearsal", "Archive templates"]
      );
    }
    if (/论文|答辩|thesis/.test(text)) {
      return bi(
        ["建立论文索引", "核对引用与证据", "模拟评委提问", "修订薄弱论证", "完成完整答辩", "归档答辩材料"],
        ["Index the thesis", "Check citations", "Mock committee questions", "Revise weak evidence", "Run the defence", "Archive materials"]
      );
    }
    if (/汇报|演示|report|presentation/.test(text)) {
      return bi(
        ["确认听众与决策", "整理核心数据", "搭建一页结构", "彩排并修订", "完成正式汇报", "归档复盘"],
        ["Clarify the decision", "Gather core data", "Build one page", "Rehearse and revise", "Deliver the report", "Archive the review"]
      );
    }
    if (/谈判|negotiation|合作/.test(text)) {
      return bi(
        ["确认核心利益", "列出底线与备选", "准备交换条件", "模拟对方回应", "形成协议", "复盘边界"],
        ["Clarify interests", "List limits and alternatives", "Prepare trades", "Rehearse responses", "Form an agreement", "Review boundaries"]
      );
    }
    return bi(
      ["明确完成标准", "整理现有材料", "完成核心初稿", "验证并修订", "交付最终成果", "归档可复用部分"],
      ["Define done", "Collect materials", "Build the first version", "Verify and revise", "Deliver the outcome", "Archive what is reusable"]
    );
  }

  function buildAdaptiveStages(title, output, due) {
    const days = planDaysUntil(due);
    const count = days <= 3 ? 3 : days <= 10 ? 4 : days <= 21 ? 5 : 6;
    let titles = adaptiveStageTitles(title, output);
    if (titles.length > count) titles = [...titles.slice(0, count - 1), titles[titles.length - 1]];
    const dates = planTaskDates(due, titles.length);
    return titles.map((taskTitle, index) => ({
      id: uid(),
      title: taskTitle,
      due: dates[index],
      done: false,
      completedAt: "",
    }));
  }

  function localPlanAnalysis(title, output, due) {
    const stages = adaptiveStageTitles(title, output);
    return {
      focus: stages[0],
      risk: planDaysUntil(due) <= 3
        ? bi("时间较短，优先完成最小可验证闭环", "Short deadline: complete the smallest verifiable loop first")
        : bi("避免范围持续扩张，先确认可交付结果", "Avoid scope creep; define the deliverable first"),
      next_step: stages[0],
      source: "local",
    };
  }

  function normalizePlan(plan) {
    plan.kind = plan.kind === "custom" ? "custom" : "system";
    plan.priority = Boolean(plan.priority);
    if (plan.color === "ink") plan.color = "mint";
    plan.color = PLAN_TONES.includes(plan.color) ? plan.color : planToneFor(plan.id || plan.title);
    plan.tasks = Array.isArray(plan.tasks) ? plan.tasks : [];
    plan.analysis = plan.analysis && typeof plan.analysis === "object"
      ? plan.analysis
      : localPlanAnalysis(plan.title, plan.output || "", plan.due);
    return plan;
  }

  function setPlanCreateMode(mode, shouldFocus = true) {
    planCreateMode = mode === "custom" ? "custom" : "system";
    $$("#planCreateMode button").forEach((button) =>
      button.classList.toggle("is-active", button.dataset.planMode === planCreateMode)
    );
    $("#systemPlanFields").hidden = planCreateMode !== "system";
    $("#freePlanFields").hidden = planCreateMode !== "custom";
    if (shouldFocus) {
      $(planCreateMode === "custom" ? "#freePlanTitle" : "#goalTitle")?.focus();
    }
  }

  function resetPlanForm() {
    $("#goalTitle").value = "";
    $("#goalDate").value = "";
    $("#goalOutput").value = "";
    $("#freePlanTitle").value = "";
    $("#freePlanDate").value = "";
    $("#goalItems").value = "";
    $("#planFormPanel").hidden = true;
    setPlanCreateMode("system", false);
  }

  function createPlan() {
    const isCustom = planCreateMode === "custom";
    const title = $(isCustom ? "#freePlanTitle" : "#goalTitle").value.trim();
    const output = isCustom ? "" : $("#goalOutput").value.trim();
    const defaultDue = new Date();
    defaultDue.setDate(defaultDue.getDate() + 7);
    const due = $(isCustom ? "#freePlanDate" : "#goalDate").value || dateInputValue(defaultDue);
    if (!title || (isCustom && !$("#goalItems").value.trim())) {
      toast(
        isCustom
          ? bi("请填写清单名称和任务", "Enter a list name and tasks")
          : bi("请填写任务和截止日期", "Enter a task and deadline"),
        "error"
      );
      return;
    }
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const deadline = new Date(`${due}T18:00:00`);
    if (deadline <= today) {
      toast(bi("截止日期必须晚于今天", "Deadline must be after today"), "error");
      return;
    }
    const customItems = isCustom
      ? $("#goalItems").value
        .split(/\n+/)
        .map((item) => item.replace(/^\s*(?:[-*•]|\d+[.)、])\s*/, "").trim())
        .filter(Boolean)
        .slice(0, 20)
      : [];
    const tasks = isCustom
      ? customItems.map((item) => ({ id: uid(), title: item, due, done: false, completedAt: "" }))
      : buildAdaptiveStages(title, output, due);
    const plan = {
      id: uid(),
      title,
      due,
      output,
      kind: isCustom ? "custom" : "system",
      priority: false,
      color: PLAN_TONES[state.plans.length % PLAN_TONES.length],
      analysis: isCustom
        ? { focus: bi("按自己的清单推进", "Move through your own list"), risk: "", next_step: customItems[0] || "", source: "custom" }
        : localPlanAnalysis(title, output, due),
      createdAt: nowIso(),
      archived: false,
      archivedAt: "",
      tasks,
    };
    state.plans.unshift(plan);
    planFilter = "active";
    saveState();
    resetPlanForm();
    renderPlan();
    renderToday();
    addEvent("plan", "plan_created", { title, due, output, kind: plan.kind }, bi("新增推进计划", "Plan created"), title);
    setStatus(bi("计划已建立", "Plan created"), "saved");
  }

  function planComplete(plan) {
    return Boolean(plan.tasks?.length) && plan.tasks.every((task) => task.done);
  }

  async function analyzePlan(planId, button) {
    const plan = state.plans.find((item) => item.id === planId);
    if (!plan || plan.archived) return;
    setBusy(button, true);
    setStatus(bi("正在分析任务阶段", "Analyzing task stages"), "working");
    try {
      const data = await api("/api/plan/analyze", {
        method: "POST",
        body: {
          title: plan.title,
          output: plan.output || "",
          days: planDaysUntil(plan.due),
          lang: lang(),
        },
      });
      if (data.code === -1) throw new Error(data.error);
      const completed = new Map(
        plan.tasks.filter((task) => task.done).map((task) => [task.title.trim(), task])
      );
      const phases = Array.isArray(data.phases) ? data.phases.slice(0, 7) : [];
      if (phases.length >= 3) {
        const dates = planTaskDates(plan.due, phases.length);
        plan.tasks = phases.map((phase, index) => {
          const previous = completed.get(String(phase).trim());
          return {
            id: previous?.id || uid(),
            title: String(phase).trim(),
            due: dates[index],
            done: Boolean(previous?.done),
            completedAt: previous?.completedAt || "",
          };
        });
      }
      plan.analysis = {
        focus: data.focus,
        risk: data.risk,
        next_step: data.next_step,
        source: data.source,
      };
      saveState();
      renderPlan();
      if (desktopNotePlanId === plan.id) renderDesktopNote(plan);
      setStatus(
        data.source === "ai"
          ? bi("AI 已更新任务阶段", "AI updated the stages")
          : bi("已生成任务阶段", "Task stages generated"),
        "saved"
      );
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function renderPlan() {
    state.plans.forEach(normalizePlan);
    $$("[data-plan-filter]").forEach((button) =>
      button.classList.toggle("is-active", button.dataset.planFilter === planFilter)
    );
    const plans = state.plans.filter((plan) => {
      const complete = planComplete(plan);
      if (planFilter === "archived") return plan.archived;
      if (plan.archived) return false;
      if (planFilter === "ready") return complete;
      return !complete;
    }).sort((a, b) => {
      if (Boolean(a.priority) !== Boolean(b.priority)) return a.priority ? -1 : 1;
      return new Date(a.due || 0) - new Date(b.due || 0);
    });
    $("#planCount").textContent = String(plans.length).padStart(2, "0");
    if (!plans.length) {
      const message =
        planFilter === "archived"
          ? bi("暂无归档", "No archived notes")
          : planFilter === "ready"
            ? bi("暂无待归档便签", "Nothing ready to archive")
            : bi("暂无进行中的便签", "No active notes");
      $("#planGrid").innerHTML = `<div class="task-note-empty">${message}</div>`;
      return;
    }
    $("#planGrid").innerHTML = plans
      .map((plan, index) => {
        const complete = planComplete(plan);
        const done = plan.tasks.filter((task) => task.done).length;
        const percent = Math.round((done / Math.max(plan.tasks.length, 1)) * 100);
        const analysisFocus = plan.analysis?.focus || plan.analysis?.next_step || bi("下一步", "Next step");
        const analysisRisk = plan.analysis?.risk || bi("暂无额外风险", "No extra risks");
        const analysisNext = plan.analysis?.next_step || analysisFocus;
        return `
          <article class="task-note note-tone-${esc(plan.color)} ${plan.priority ? "is-priority" : ""} ${complete ? "is-complete" : ""} ${plan.archived ? "is-archived" : ""}" data-plan-id="${esc(plan.id)}" style="--note-tilt:${((index % 3) - 1) * 0.28}deg" title="${esc(plan.output || "")}">
            <span class="task-note__tape"></span>
            <div class="task-note__head">
              <span class="task-note__date">
                <i>${plan.kind === "custom" ? "✎" : "◎"}</i>
                ${esc(plan.due)} · ${done}/${plan.tasks.length}
              </span>
              <div class="task-note__head-actions">
                ${plan.archived ? `<span class="task-note__status">${bi("已归档", "Archived")}</span>` : `
                  ${plan.kind !== "custom" ? `<button class="note-icon-btn note-ai-button" type="button" data-analyze-plan="${esc(plan.id)}" aria-label="${bi("AI 分析任务", "Analyze task with AI")}" title="${bi("AI 分析任务", "Analyze task with AI")}"><svg aria-hidden="true"><use href="#icon-spark"></use></svg></button>` : ""}
                  <button class="note-icon-btn note-star-button ${plan.priority ? "is-active" : ""}" type="button" data-star-plan="${esc(plan.id)}" aria-pressed="${plan.priority ? "true" : "false"}" aria-label="${bi("标记重点", "Mark priority")}" title="${bi("标记重点", "Mark priority")}"><svg aria-hidden="true"><use href="#icon-star"></use></svg></button>`}
              </div>
            </div>
            <h2>${esc(plan.title)}</h2>
            <div class="task-note__progress"><span style="width:${percent}%"></span></div>
            <div class="task-note__steps">
              ${plan.tasks.map((task, taskIndex) => `
                <label class="note-step ${task.done ? "is-done" : ""}">
                  <input type="checkbox" data-note-task="${esc(task.id)}" ${task.done ? "checked" : ""} ${plan.archived ? "disabled" : ""}>
                  <b>${String(taskIndex + 1).padStart(2, "0")}</b>
                  <span>${esc(task.title)}</span>
                </label>`).join("")}
            </div>
            <div class="note-analysis-block">
              <button class="note-analysis" type="button" data-toggle-plan-analysis aria-expanded="false" aria-controls="note-analysis-${esc(plan.id)}" aria-label="${bi("展开 AI 分析", "Expand AI analysis")}">
                <span><svg aria-hidden="true"><use href="#icon-spark"></use></svg></span>
                <p>${esc(analysisFocus)}</p>
                <svg class="note-analysis-arrow" aria-hidden="true"><use href="#icon-chevron-right"></use></svg>
              </button>
              <div class="note-analysis-detail" id="note-analysis-${esc(plan.id)}" hidden>
                <div>
                  <svg aria-hidden="true"><use href="#icon-alert"></use></svg>
                  <p>${esc(analysisRisk)}</p>
                </div>
                <div>
                  <svg aria-hidden="true"><use href="#icon-arrow"></use></svg>
                  <p>${esc(analysisNext)}</p>
                </div>
              </div>
            </div>
            <div class="task-note__foot note-actions">
              ${plan.archived
                ? `<span class="note-action note-action--quiet">${bi("已保存", "Saved")}</span>`
                : `<button class="note-icon-btn" type="button" data-desktop-note="${esc(plan.id)}" aria-label="${bi("显示到桌面", "Open on desktop")}" title="${bi("显示到桌面", "Open on desktop")}"><svg aria-hidden="true"><use href="#icon-monitor"></use></svg></button>
                   <button class="note-icon-btn" type="button" data-note-calendar="${esc(plan.id)}" aria-label="${bi("导出日历", "Export calendar")}" title="${bi("导出日历", "Export calendar")}"><svg aria-hidden="true"><use href="#icon-plan"></use></svg></button>
                   ${complete ? `<button class="note-icon-btn note-archive-button" type="button" data-archive-note="${esc(plan.id)}" aria-label="${bi("归档便签", "Archive note")}" title="${bi("归档便签", "Archive note")}"><svg aria-hidden="true"><use href="#icon-check"></use></svg></button>` : ""}`}
            </div>
          </article>`;
      })
      .join("");

    $$("[data-star-plan]").forEach((button) => {
      button.addEventListener("click", () => {
        const plan = state.plans.find((item) => item.id === button.dataset.starPlan);
        if (!plan) return;
        plan.priority = !plan.priority;
        saveState();
        renderPlan();
        renderToday();
        setStatus(plan.priority ? bi("已标记为重点", "Marked as priority") : bi("已取消重点", "Priority removed"), "saved");
      });
    });
    $$("[data-analyze-plan]").forEach((button) => {
      button.addEventListener("click", () => analyzePlan(button.dataset.analyzePlan, button));
    });
    $$("[data-toggle-plan-analysis]").forEach((button) => {
      button.addEventListener("click", () => {
        const detail = document.getElementById(button.getAttribute("aria-controls"));
        if (!detail) return;
        const expanded = button.getAttribute("aria-expanded") === "true";
        button.setAttribute("aria-expanded", String(!expanded));
        button.setAttribute(
          "aria-label",
          expanded ? bi("展开 AI 分析", "Expand AI analysis") : bi("收起 AI 分析", "Collapse AI analysis")
        );
        detail.hidden = expanded;
      });
    });
    $$("[data-note-task]").forEach((checkbox) => {
      checkbox.addEventListener("change", () => {
        const planId = checkbox.closest("[data-plan-id]").dataset.planId;
        const plan = state.plans.find((item) => item.id === planId);
        const task = plan.tasks.find((item) => item.id === checkbox.dataset.noteTask);
        if (!task) return;
        task.done = checkbox.checked;
        task.completedAt = checkbox.checked ? nowIso() : "";
        saveState();
        if (planComplete(plan)) {
          planFilter = "ready";
          setStatus(bi("小任务全部完成，可揉成纸团归档", "All steps complete; ready to crumple"), "saved");
        } else if (planFilter === "ready") {
          planFilter = "active";
        }
        renderPlan();
        renderToday();
        if (desktopNotePlanId === plan.id) renderDesktopNote(plan);
        if (checkbox.checked) {
          addEvent("plan", "task_completed", { plan_id: plan.id, task: task.title }, bi("完成推进步骤", "Action completed"), task.title);
          celebrate(45);
        }
      });
    });
    $$("[data-desktop-note]").forEach((button) => {
      button.addEventListener("click", () => openDesktopNote(button.dataset.desktopNote));
    });
    $$("[data-note-calendar]").forEach((button) => {
      button.addEventListener("click", () => exportCalendar(button.dataset.noteCalendar));
    });
    $$("[data-archive-note]").forEach((button) => {
      button.addEventListener("click", () => archivePlan(button.dataset.archiveNote));
    });
  }

  function exportCalendar(planId) {
    const plan = state.plans.find((item) => item.id === planId);
    if (!plan) return;
    const lines = [
      "BEGIN:VCALENDAR",
      "VERSION:2.0",
      "PRODID:-//MindPile//Plan//CN",
    ];
    plan.tasks.forEach((task) => {
      lines.push(
        "BEGIN:VEVENT",
        `UID:${task.id}@cognitive.studio`,
        `DTSTART;VALUE=DATE:${task.due.replaceAll("-", "")}`,
        `SUMMARY:${task.title.replaceAll("\n", " ")}`,
        `DESCRIPTION:${String(plan.output || "").replaceAll("\n", " ")}`,
        "END:VEVENT"
      );
    });
    lines.push("END:VCALENDAR");
    const blob = new Blob([lines.join("\r\n")], { type: "text/calendar;charset=utf-8" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "cognitive_plan.ics";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  }

  function archivePlan(planId) {
    const plan = state.plans.find((item) => item.id === planId);
    if (!plan || !planComplete(plan) || plan.archived) return;
    const paper = $("#crumplePaper");
    paper.innerHTML = `
      <span class="kicker">${bi("已完成", "Completed")}</span>
      <h3>${esc(plan.title)}</h3>
      <p>${esc(plan.output || "")}</p>
      <p>${plan.tasks.map((task) => `✓ ${esc(task.title)}`).join("<br>")}</p>`;
    $("#crumpleOverlay").hidden = false;
    paper.classList.remove("is-crumpling");
    void paper.offsetWidth;
    paper.classList.add("is-crumpling");
    setStatus(bi("正在归档已完成便签", "Archiving completed note"), "working");
    setTimeout(() => {
      plan.archived = true;
      plan.archivedAt = nowIso();
      saveState();
      $("#crumpleOverlay").hidden = true;
      if (desktopNotePlanId === plan.id) closeDesktopNote();
      planFilter = "active";
      renderPlan();
      renderToday();
      addEvent("plan", "plan_archived", { plan_id: plan.id, title: plan.title }, bi("完成并归档便签", "Note archived"), plan.title);
      setStatus(bi("便签已归档到成果库", "Note archived"), "saved");
    }, 900);
  }

  function desktopNoteHtml(plan, animate = false) {
    normalizePlan(plan);
    const done = plan.tasks.filter((task) => task.done).length;
    const percent = Math.round((done / Math.max(plan.tasks.length, 1)) * 100);
    const complete = planComplete(plan);
    return `
      <main class="desktop-note tone-${esc(plan.color)} ${plan.priority ? "is-priority" : ""} ${complete ? "is-complete" : ""} ${animate ? "is-morphing" : ""}">
        <header>
          <span>${esc(plan.due)}</span>
          <span class="head-actions">
            <button class="priority ${plan.priority ? "is-active" : ""}" type="button" id="priorityFromDesktop" aria-label="${bi("标记重点", "Mark priority")}">★</button>
            <button type="button" id="closeDesktopNote" aria-label="${bi("关闭桌面便签", "Close desktop note")}">×</button>
          </span>
        </header>
        <h1>${esc(plan.title)}</h1>
        <div class="status-line"><i></i><span>${done} / ${plan.tasks.length}</span><strong>${percent}%</strong></div>
        <div class="progress"><span style="width:${percent}%"></span></div>
        <div class="steps">
          ${plan.tasks.map((task, index) => `
            <label class="${task.done ? "done" : ""}">
              <input type="checkbox" data-pip-task="${esc(task.id)}" ${task.done ? "checked" : ""}>
              <b>${String(index + 1).padStart(2, "0")}</b>
              <span>${esc(task.title)}</span>
            </label>`).join("")}
        </div>
        <div class="focus-line"><span>AI</span><p>${esc(plan.analysis?.focus || plan.analysis?.next_step || "")}</p></div>
        <footer>${complete
          ? `<button type="button" id="archiveFromDesktop">${bi("揉成纸团并归档", "Crumple and archive")}</button>`
          : ""}</footer>
      </main>`;
  }

  function desktopNoteStyle() {
    return `
      *{box-sizing:border-box}
      html,body{margin:0;min-height:100%;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
      body{background:radial-gradient(circle at 20% 0,rgba(255,255,255,.72),transparent 55%),#dddfde;color:#172027;padding:12px}
      .desktop-note{position:relative;min-height:calc(100vh - 24px);padding:24px 21px;border:1px solid rgba(63,103,134,.16);border-radius:5px 15px 8px 12px;background:repeating-linear-gradient(0deg,rgba(63,103,134,.025) 0,rgba(63,103,134,.025) 1px,transparent 1px,transparent 25px),#f4f8fa;box-shadow:0 18px 40px -20px rgba(36,48,54,.3);display:flex;flex-direction:column}
      .desktop-note::after{content:"";position:absolute;right:0;bottom:0;width:35px;height:35px;background:linear-gradient(135deg,transparent 48%,rgba(130,174,213,.2) 49%,rgba(250,252,252,.96) 100%)}
      header{display:flex;justify-content:space-between;align-items:center;color:#5c7483;font-size:11px;font-weight:650}
      header button{width:30px;height:30px;border:1px solid rgba(63,103,134,.14);border-radius:50%;background:rgba(255,255,255,.56);color:#405766;font-size:20px;line-height:1}
      h1{margin:18px 0 9px;font-size:25px;line-height:1.18;letter-spacing:-.03em}
      p{margin:0 0 15px;color:#556a75;font-size:11px;line-height:1.6}
      .progress{height:5px;margin-bottom:15px;border-radius:99px;background:rgba(63,103,134,.1);overflow:hidden}
      .progress span{display:block;height:100%;border-radius:inherit;background:linear-gradient(90deg,#82aed5,#ddfe29);transition:width .45s cubic-bezier(.16,1,.3,1)}
      .steps{display:flex;flex-direction:column;gap:2px}
      .steps label{padding:9px 0;display:grid;grid-template-columns:22px 1fr;gap:8px;align-items:start;border-top:1px solid rgba(63,103,134,.1);font-size:12px;line-height:1.45;cursor:pointer}
      .steps label:first-child{border-top:0}
      .steps input{width:17px;height:17px;accent-color:#5e88aa}
      .steps .done span{color:#89969d;text-decoration:line-through}
      footer{margin-top:auto;padding-top:14px;color:#697a82;font-size:10px;line-height:1.5}
      footer button{width:100%;min-height:39px;border:0;border-radius:999px;background:#ddfe29;color:#111415;font:650 12px -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif}
      .desktop-note.is-complete{background:repeating-linear-gradient(0deg,rgba(120,146,15,.03) 0,rgba(120,146,15,.03) 1px,transparent 1px,transparent 25px),#f2f8f5;border-color:rgba(120,146,15,.2)}
      @media (prefers-reduced-motion: reduce){*{transition-duration:.01ms!important}}
      :root{--ink:#000;--fog:#dddfde;--blue:#82aed5;--lime:#ddfe29}
      html,body{width:100%;height:100%;overflow:hidden;background:radial-gradient(circle at 18% 0,rgba(255,255,255,.86),transparent 55%),#dddfde}
      body{padding:10px;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Source Han Sans SC","Microsoft YaHei",sans-serif}
      .desktop-note{--note-bg:#fff;--note-ink:#000;width:calc(100% - 10px);height:calc(100% - 10px);min-height:0;margin:5px;padding:22px;overflow:hidden;border:1px solid rgba(0,0,0,.10);border-radius:26px;background:var(--note-bg);color:var(--note-ink);box-shadow:0 24px 54px -24px rgba(24,31,28,.35);transform-origin:50% 100%}
      .desktop-note.is-morphing{animation:desktopFluidOpen 720ms cubic-bezier(.16,1,.3,1) both}
      .desktop-note.tone-fog{--note-bg:#e7e9e8}
      .desktop-note.tone-blue{--note-bg:#dceaf5}
      .desktop-note.tone-mint{--note-bg:#edf3de}
      .desktop-note::before{content:"";position:absolute;left:50%;top:-1px;width:64px;height:12px;border-radius:0 0 8px 8px;background:rgba(255,255,255,.48);transform:translateX(-50%)}
      .desktop-note > *{position:relative;z-index:1}
      .desktop-note.is-morphing > *{animation:desktopContentIn 420ms 230ms cubic-bezier(.16,1,.3,1) both}
      header{color:color-mix(in srgb,var(--note-ink) 58%,transparent);font-size:12px}
      .head-actions{display:flex;gap:6px}
      header button{width:36px;height:36px;border-color:color-mix(in srgb,var(--note-ink) 12%,transparent);color:var(--note-ink);background:color-mix(in srgb,var(--note-bg) 70%,white);font-size:18px}
      header .priority.is-active{color:#000;border-color:rgba(221,254,41,.7);background:var(--lime)}
      h1{margin:16px 0 12px;color:var(--note-ink);font-size:26px;line-height:1.16;letter-spacing:-.04em}
      .status-line{display:grid;grid-template-columns:8px 1fr auto;align-items:center;gap:7px;color:color-mix(in srgb,var(--note-ink) 58%,transparent);font-size:12px}
      .status-line i{width:7px;height:7px;border-radius:50%;background:var(--lime)}
      .status-line strong{color:var(--note-ink)}
      .progress{height:5px;margin:8px 0 14px;background:color-mix(in srgb,var(--note-ink) 10%,transparent)}
      .progress span{background:var(--blue)}
      .steps{overflow:auto}
      .steps label{grid-template-columns:20px 24px 1fr;color:var(--note-ink);border-color:color-mix(in srgb,var(--note-ink) 9%,transparent);font-size:13px}
      .steps b{color:color-mix(in srgb,var(--note-ink) 44%,transparent);font-size:11px;font-weight:500}
      .steps .done span{color:color-mix(in srgb,var(--note-ink) 45%,transparent)}
      .focus-line{margin-top:14px;padding:10px 11px;border:1px solid color-mix(in srgb,var(--note-ink) 8%,transparent);border-radius:12px;display:grid;grid-template-columns:24px 1fr;gap:7px;align-items:start;background:color-mix(in srgb,var(--note-bg) 70%,white)}
      .focus-line span{width:22px;height:22px;border-radius:7px;display:grid;place-items:center;color:#000;background:var(--lime);font-size:8px;font-weight:700}
      .focus-line p{margin:0;color:color-mix(in srgb,var(--note-ink) 68%,transparent);font-size:12px;line-height:1.5}
      footer{color:color-mix(in srgb,var(--note-ink) 50%,transparent);font-size:12px}
      footer button{min-height:44px;color:#000;background:var(--lime);font-size:13px}
      @keyframes desktopFluidOpen{0%{width:220px;height:62px;margin:calc(50vh - 31px) auto;border-radius:999px;transform:translateY(12px) scale(.9);opacity:.45}48%{width:280px;height:172px;margin:calc(50vh - 86px) auto;border-radius:52px;transform:translateY(8px) scale(.97);opacity:.82}100%{width:calc(100% - 10px);height:calc(100% - 10px);margin:5px;border-radius:26px;transform:translateY(0) scale(1);opacity:1}}
      @keyframes desktopContentIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
    `;
  }

  function renderDesktopNote(plan, animate = false) {
    if (!desktopNoteWindow || desktopNoteWindow.closed) return;
    const doc = desktopNoteWindow.document;
    doc.body.innerHTML = desktopNoteHtml(plan, animate);
    doc.querySelector("#closeDesktopNote")?.addEventListener("click", closeDesktopNote);
    doc.querySelector("#priorityFromDesktop")?.addEventListener("click", () => {
      plan.priority = !plan.priority;
      saveState();
      renderPlan();
      renderToday();
      renderDesktopNote(plan, false);
    });
    doc.querySelector("#archiveFromDesktop")?.addEventListener("click", () => {
      closeDesktopNote();
      archivePlan(plan.id);
    });
    doc.querySelectorAll("[data-pip-task]").forEach((checkbox) => {
      checkbox.addEventListener("change", () => {
        const task = plan.tasks.find((item) => item.id === checkbox.dataset.pipTask);
        if (!task) return;
        task.done = checkbox.checked;
        task.completedAt = task.done ? nowIso() : "";
        saveState();
        if (planComplete(plan)) {
          planFilter = "ready";
          setStatus(bi("小任务全部完成，可揉成纸团归档", "All steps complete; ready to crumple"), "saved");
        } else if (planFilter === "ready") {
          planFilter = "active";
        }
        renderPlan();
        renderToday();
        renderDesktopNote(plan, false);
        if (task.done) {
          addEvent("plan", "task_completed", { plan_id: plan.id, task: task.title }, bi("完成推进步骤", "Action completed"), task.title);
          celebrate(45);
        }
      });
    });
  }

  async function openDesktopNote(planId) {
    const plan = state.plans.find((item) => item.id === planId);
    if (!plan) return;
    desktopNotePlanId = planId;
    if (desktopNoteWindow && !desktopNoteWindow.closed) {
      renderDesktopNote(plan, false);
      desktopNoteWindow.focus();
      toast(bi("已切换桌面便签", "Desktop note switched"));
      return;
    }
    let pinned = "documentPictureInPicture" in window;
    try {
      if (pinned) {
        try {
          desktopNoteWindow = await window.documentPictureInPicture.requestWindow({
            width: 360,
            height: 540,
          });
        } catch {
          pinned = false;
        }
      }
      if (!desktopNoteWindow) {
        desktopNoteWindow = window.open(
          "",
          "cognitiveDesktopNote",
          "popup=yes,width=380,height=560"
        );
        if (!desktopNoteWindow) throw new Error("popup-blocked");
      }
      desktopNoteWindow.document.title = bi("桌面任务便签", "Desktop task note");
      desktopNoteWindow.document.head.innerHTML = `<meta charset="UTF-8"><style>${desktopNoteStyle()}</style>`;
      renderDesktopNote(plan, true);
      desktopNoteWindow.addEventListener("pagehide", () => {
        desktopNoteWindow = null;
        desktopNotePlanId = "";
      });
      if (!pinned) {
        toast(bi("当前浏览器不支持置顶浮窗，已打开普通弹窗", "This browser cannot pin the window; a normal popup was opened"));
      }
      setStatus(bi("任务便签已显示到桌面", "Task note opened on desktop"), "saved");
    } catch (error) {
      desktopNoteWindow = null;
      desktopNotePlanId = "";
      toast(
        error.message === "popup-blocked"
          ? bi("浮窗被浏览器拦截，请允许弹窗", "The floating window was blocked; allow popups")
          : bi("当前浏览器无法打开桌面浮签", "This browser cannot open the desktop note"),
        "error"
      );
    }
  }

  function closeDesktopNote() {
    try {
      desktopNoteWindow?.close();
    } catch {}
    desktopNoteWindow = null;
    desktopNotePlanId = "";
  }

  function bindPlan() {
    $("#createPlanButton").addEventListener("click", createPlan);
    $("#togglePlanFormButton").addEventListener("click", () => {
      $("#planFormPanel").hidden = false;
      setPlanCreateMode("system");
    });
    $("#newFreeListButton").addEventListener("click", () => {
      $("#planFormPanel").hidden = false;
      setPlanCreateMode("custom");
    });
    $("#closePlanFormButton").addEventListener("click", () => {
      $("#planFormPanel").hidden = true;
    });
    $$("#planCreateMode button").forEach((button) => {
      button.addEventListener("click", () => setPlanCreateMode(button.dataset.planMode));
    });
    $$("[data-plan-filter]").forEach((button) => {
      button.addEventListener("click", () => {
        planFilter = button.dataset.planFilter;
        renderPlan();
      });
    });
  }

  // RESEARCH
  function researchCitation(project, sourceId) {
    const index = (project?.sources || []).findIndex((source) => source.id === sourceId);
    return index >= 0 ? `[${index + 1}]` : "";
  }

  function researchCitationButtons(project, sourceIds = []) {
    return (sourceIds || [])
      .map((sourceId) => {
        const label = researchCitation(project, sourceId);
        return label
          ? `<button type="button" data-research-citation="${esc(sourceId)}">${esc(label)}</button>`
          : "";
      })
      .join("");
  }

  function researchMethodLabel(value) {
    const text = String(value || "—").trim();
    return text.length > 44 ? `${text.slice(0, 42)}…` : text;
  }

  function researchClaimParagraphs(project, items = []) {
    return items
      .map((item) => `<p>${esc(item.text || "")}${item.source_ids?.length ? `<span class="research-inline-citations">${researchCitationButtons(project, item.source_ids)}</span>` : ""}</p>`)
      .join("");
  }

  function researchReviewHtml(project) {
    const review = project?.review;
    if (!review) {
      const summary = project?.synthesis?.summary;
      return summary
        ? `<div class="research-synthesis-copy"><p>${esc(summary)}</p></div>`
        : `<div class="research-synthesis-empty"><span><svg aria-hidden="true"><use href="#icon-spark"></use></svg></span><strong>${bi("等待证据综述", "Waiting for synthesis")}</strong></div>`;
    }
    const mode = project.analysis_source === "ai" ? bi("AI 分析", "AI analysis") : bi("本地回退", "Local fallback");
    return `
      <article class="research-review-document">
        <header class="research-review-header">
          <span class="research-review-mode" data-mode="${esc(project.analysis_source || "local")}">${mode}</span>
          <h3>${esc(review.title || project.title)}</h3>
          <p>${esc(review.abstract || "")}</p>
          <div class="research-keywords">${(review.keywords || []).map((keyword) => `<span>${esc(keyword)}</span>`).join("")}</div>
        </header>
        <section class="research-review-section">
          <div class="research-review-section-head"><span>01</span><h4>${bi("研究背景与问题", "Background and question")}</h4></div>
          ${researchClaimParagraphs(project, review.introduction?.background || [])}
          <blockquote>${esc(review.introduction?.research_question || project.question || "")}</blockquote>
          <div class="research-rationale-grid">
            <article>
              <span>${bi("理论依据", "Theoretical rationale")}</span>
              ${researchClaimParagraphs(project, review.introduction?.theoretical_rationale || review.introduction?.importance || [])}
            </article>
            <article>
              <span>${bi("现实意义", "Practical relevance")}</span>
              ${researchClaimParagraphs(project, review.introduction?.practical_rationale || review.introduction?.importance || [])}
            </article>
          </div>
        </section>
        <section class="research-review-section">
          <div class="research-review-section-head"><span>02</span><h4>${bi("研究现状", "Current research")}</h4></div>
          <div class="research-review-themes">
            ${(review.status || []).map((item) => `<article>
              <strong>${esc(item.theme)}</strong>
              <p>${esc(item.summary)}</p>
              <div><span>${(item.methods || []).map(esc).join(" · ") || bi("方法未报告", "Method not reported")}</span>${researchCitationButtons(project, item.source_ids)}</div>
            </article>`).join("")}
          </div>
        </section>
        <section class="research-review-section research-review-dual">
          <div>
            <div class="research-review-section-head"><span>03</span><h4>${bi("主要贡献", "Contributions")}</h4></div>
            <div class="research-review-list">
              ${(review.contributions || []).map((item) => `<p>${esc(item.text)}${researchCitationButtons(project, item.source_ids)}</p>`).join("")}
            </div>
          </div>
          <div>
            <div class="research-review-section-head"><span>04</span><h4>${bi("研究局限", "Limitations")}</h4></div>
            <div class="research-review-list">
              ${(review.limitations || []).map((item) => `<p>${esc(item.text)}${researchCitationButtons(project, item.source_ids)}</p>`).join("")}
            </div>
          </div>
        </section>
        <section class="research-review-section">
          <div class="research-review-section-head"><span>05</span><h4>${bi("改进方向与解决方案", "Directions and solutions")}</h4></div>
          <div class="research-direction-list">
            ${(review.directions || []).map((item, index) => `<article>
              <span>${String(index + 1).padStart(2, "0")}</span>
              <div><strong>${esc(item.problem)}</strong><p>${esc(item.direction)}</p><small>${esc(item.solution)}</small></div>
              <div>${researchCitationButtons(project, item.source_ids)}</div>
            </article>`).join("")}
          </div>
        </section>
        <section class="research-review-section">
          <div class="research-review-section-head"><span>06</span><h4>${bi("结论", "Conclusion")}</h4></div>
          ${researchClaimParagraphs(project, review.conclusion || [])}
        </section>
        <section class="research-review-section research-references">
          <div class="research-review-section-head"><span>07</span><h4>${bi("参考文献", "References")}</h4></div>
          <ol>${(review.references || []).map((item) => `<li><span>[${item.index}]</span><p><strong>${esc(item.title)}</strong><br>${esc(item.authors)} · ${esc(item.year)} · ${item.venue ? esc(item.venue) : bi("来源未提供", "Venue not provided")}${item.doi ? ` · ${esc(item.doi)}` : ""}</p></li>`).join("")}</ol>
        </section>
        <div class="research-bridge-actions">
          <button type="button" data-research-bridge="practice">${bi("用于答辩训练", "Use in defence practice")}</button>
          <button type="button" data-research-bridge="data">${bi("转为数据验证", "Turn into data validation")}</button>
          <button type="button" data-research-bridge="plan">${bi("转为推进任务", "Create a plan")}</button>
        </div>
      </article>`;
  }

  function researchMemoryRelationLabel(relation) {
    return {
      support: bi("可能支持", "Support"),
      conflict: bi("可能冲突", "Conflict"),
      method: bi("方法可复用", "Reusable method"),
      related: bi("主题相关", "Related"),
    }[relation] || relation;
  }

  function renderResearchMemoryPanel(project) {
    const brief = project?.memory_brief || {};
    const counts = brief.counts || {};
    const impact = project?.memory_impact || null;
    const related = brief.related || [];
    $("#researchMemoryMeta").textContent = [
      `${counts.related || 0} ${bi("相关", "related")}`,
      `${counts.conflicts || 0} ${bi("冲突", "conflicts")}`,
      `${counts.methods || 0} ${bi("方法", "methods")}`,
    ].join(" · ");
    $("#researchMemoryBrief").innerHTML = related.length
      ? `
        <div class="research-memory-stats">
          <span><b>${counts.supports || 0}</b>${bi("条可相互支持", "support signals")}</span>
          <span><b>${counts.conflicts || 0}</b>${bi("条潜在冲突", "potential conflicts")}</span>
          <span><b>${counts.gaps || 0}</b>${bi("个已有缺口", "existing gaps")}</span>
        </div>
        <div class="research-memory-list">
          ${related.slice(0, 5).map((item) => `
            <button type="button" data-research-memory-item="${esc(item.id)}" data-relation="${esc(item.relation)}">
              <span>${esc(researchMemoryRelationLabel(item.relation))}</span>
              <strong>${esc(item.title)}</strong>
              <small>${esc(item.reason)} · ${esc(item.content)}</small>
            </button>`).join("")}
        </div>`
      : `<div class="research-memory-empty"><span>${bi("添加文献后会自动连接已有研究记忆。", "Related research memory appears after adding a source.")}</span></div>`;
    const impactNode = $("#researchMemoryImpact");
    if (!impact) {
      impactNode.hidden = true;
      impactNode.innerHTML = "";
      return;
    }
    const groups = [
      ["new", bi("新增判断", "New"), impact.new || []],
      ["reinforced", bi("强化证据", "Reinforced"), impact.reinforced || []],
      ["conflicts", bi("潜在冲突", "Conflicts"), impact.conflicts || []],
      ["methods", bi("可复用方法", "Methods"), impact.methods || []],
    ];
    impactNode.hidden = false;
    const impactCountLabels = {
      new: bi("新增", "New"),
      reinforced: bi("强化", "Reinforced"),
      conflicts: bi("冲突", "Conflicts"),
      methods: bi("方法", "Methods"),
    };
    impactNode.innerHTML = `
      <div class="research-memory-impact-head">
        <strong>${bi("本次分析对记忆的影响", "Memory impact")}</strong>
        <span>${Object.entries(impact.counts || {}).map(([key, value]) => `${esc(impactCountLabels[key] || key)} ${Number(value) || 0}`).join(" · ")}</span>
      </div>
      <div class="research-memory-impact-grid">
        ${groups.map(([key, label, items]) => `
          <section data-impact="${esc(key)}">
            <span>${label} <b>${items.length}</b></span>
            ${items.length ? items.slice(0, 2).map((item) => `<p>${esc(item.text || item.title || item.reason || "")}</p>`).join("") : `<p>${bi("暂无", "None")}</p>`}
          </section>`).join("")}
      </div>`;
    $$("[data-research-memory-item]", $("#researchMemoryBrief")).forEach((button) => {
      button.addEventListener("click", () => {
        selectedMemoryId = button.dataset.researchMemoryItem;
        memoryLibraryCategory = "research";
        memoryLibraryDateRange = "all";
        setView("memory");
      });
    });
  }

  function renderResearchAssistant() {
    const project = researchProject;
    const sources = project?.sources || [];
    const gaps = project?.gaps || [];
    if (selectedResearchGap !== "" && Number(selectedResearchGap) >= gaps.length) {
      selectedResearchGap = "";
    }
    const activeGap = selectedResearchGap !== "" ? gaps[Number(selectedResearchGap)] : null;
    const gapSourceIds = new Set(activeGap?.source_ids || []);
    $("#researchSourceCount").textContent = String(sources.length);
    $("#researchSourceMeta").textContent = String(sources.length);
    $("#researchGapMeta").textContent = String(project?.gaps?.length || 0);
    $("#analyzeResearchButton").disabled = !sources.length;
    $("#exportResearchButton").disabled = !sources.length || !project?.review;
    $("#researchExportFormat").disabled = !sources.length || !project?.review;

    $("#researchSourceList").innerHTML = sources.length
      ? sources.map((source, index) => `
        <article class="research-source-item ${selectedResearchSource === source.id || gapSourceIds.has(source.id) ? "is-selected" : ""}" data-research-source="${esc(source.id)}">
          <div class="research-source-item-head">
            <span class="research-citation">${index + 1}</span>
            <div><strong title="${esc(source.title)}">${esc(source.title)}</strong><small>${esc([source.authors, source.year, source.venue].filter(Boolean).join(" · "))}</small></div>
            <button type="button" data-delete-research-source="${esc(source.id)}" aria-label="${bi("删除来源", "Remove source")}"><svg aria-hidden="true"><use href="#icon-close"></use></svg></button>
          </div>
          <div class="research-source-meta">
            <span title="${esc(source.method || "")}">${esc(researchMethodLabel(source.method))}</span>
            <span>n=${esc(source.sample_text || "—")}</span>
            <span class="research-source-engine" data-engine="${esc(source.grounding || "local")}">${source.grounding === "ai" ? "AI" : bi("本地", "Local")}</span>
          </div>
          <p>${(source.keywords || []).slice(0, 4).map((item) => `<b>${esc(item)}</b>`).join("")}</p>
        </article>`).join("")
      : `<div class="research-panel-empty"><svg aria-hidden="true"><use href="#icon-book"></use></svg><span>${bi("添加第一条来源", "Add the first source")}</span></div>`;

    const matrix = project?.matrix || [];
    $("#researchMatrixEmpty").hidden = Boolean(matrix.length);
    $("#researchMatrixRows").innerHTML = matrix.map((row) => `
      <tr data-research-row="${esc(row.id)}" class="${selectedResearchSource === row.id || gapSourceIds.has(row.id) ? "is-selected" : ""}">
        <td><button class="research-citation" type="button" data-research-select="${esc(row.id)}">${esc(row.citation.match(/\d+/)?.[0] || "")}</button><strong>${esc(row.title)}</strong></td>
        <td title="${esc(row.method || "")}">${esc(researchMethodLabel(row.method))}</td>
        <td>${esc(row.sample || "—")}</td>
        <td><span class="research-cell-copy">${esc(row.findings?.[0] || "—")}</span></td>
        <td><span class="research-cell-copy">${esc(row.limitations?.[0] || "—")}</span></td>
      </tr>`).join("");

    $("#researchGapList").innerHTML = gaps.length
      ? gaps.map((gap, index) => `
        <button class="research-gap-item ${selectedResearchGap === String(index) ? "is-selected" : ""}" type="button" data-research-gap="${index}">
          <span class="research-gap-index">${String(index + 1).padStart(2, "0")}</span>
          <strong>${esc(gap.title)}</strong>
          <p>${esc(gap.question)}</p>
          <span class="research-gap-foot">${(gap.source_ids || []).slice(0, 4).map((id) => `<b>${esc(researchCitation(project, id))}</b>`).join("")}</span>
        </button>`).join("")
      : `<div class="research-panel-empty"><svg aria-hidden="true"><use href="#icon-spark"></use></svg><span>${bi("生成后显示研究缺口", "Gaps appear after synthesis")}</span></div>`;

    const modeLabel = project?.analysis_source === "ai"
      ? bi("AI 分析", "AI analysis")
      : project?.analysis_source === "local"
        ? bi("本地回退", "Local fallback")
        : "";
    $("#researchSynthesisMeta").textContent = [
      modeLabel,
      project?.analyzed_at ? formatDate(project.analyzed_at, true) : "",
      project?.manuscript?.character_count ? `${formatDataNumber(project.manuscript.character_count, 0)} ${bi("字", "characters")}` : "",
    ].filter(Boolean).join(" · ");
    $("#researchSynthesis").innerHTML = researchReviewHtml(project);
    renderResearchMemoryPanel(project);

    $$("[data-research-source]", $("#researchSourceList")).forEach((node) => {
      node.addEventListener("click", (event) => {
        if (event.target.closest("[data-delete-research-source]")) return;
        selectedResearchSource = selectedResearchSource === node.dataset.researchSource
          ? ""
          : node.dataset.researchSource;
        renderResearchAssistant();
      });
    });
    $$("[data-research-gap]", $("#researchGapList")).forEach((node) => {
      node.addEventListener("click", () => {
        selectedResearchGap = selectedResearchGap === node.dataset.researchGap
          ? ""
          : node.dataset.researchGap;
        renderResearchAssistant();
      });
    });
  }

  async function saveResearchProject(showStatus = true) {
    const title = $("#researchProjectTitle").value.trim() || bi("研究项目", "Research project");
    const question = $("#researchQuestion").value.trim();
    const data = await api("/api/research/project", {
      method: "POST",
      body: { id: researchProject?.id || "", title, question },
    });
    if (data.code === -1) throw new Error(data.error);
    researchProject = data.project;
    renderResearchAssistant();
    scheduleProactiveRefresh(700);
    if (showStatus) setStatus(bi("研究项目已保存", "Research project saved"), "saved");
    return researchProject;
  }

  async function addResearchSource(payload) {
    const button = payload.file ? $("#researchFileInput") : $("#addResearchSourceButton");
    setBusy(button, true);
    try {
      if (
        !researchProject ||
        researchProject.title !== $("#researchProjectTitle").value.trim() ||
        researchProject.question !== $("#researchQuestion").value.trim()
      ) {
        await saveResearchProject(false);
      }
      const data = await api("/api/research/source", {
        method: "POST",
        body: {
          project_id: researchProject.id,
          lang: lang(),
          ...payload,
        },
      });
      if (data.code === -1) throw new Error(data.error);
      researchProject = data.project;
      $("#researchSourceText").value = "";
      selectedResearchSource = data.source?.id || "";
      renderResearchAssistant();
      scheduleProactiveRefresh(700);
      setStatus(bi("文献已加入证据矩阵", "Source added to the evidence matrix"), "saved");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  async function analyzeResearchProject() {
    if (!researchProject?.sources?.length) {
      toast(bi("先添加至少一条来源", "Add at least one source"), "error");
      return;
    }
    const button = $("#analyzeResearchButton");
    setBusy(button, true);
    try {
      if (researchProject.title !== $("#researchProjectTitle").value.trim()) {
        await saveResearchProject(false);
      }
      const data = await api("/api/research/analyze", {
        method: "POST",
        body: {
          project_id: researchProject.id,
          question: $("#researchQuestion").value.trim(),
          lang: lang(),
        },
      });
      if (data.code === -1) throw new Error(data.error);
      researchProject = data.project;
      renderResearchAssistant();
      addEvent(
        "research",
        "research_synthesis",
        {
          project_id: researchProject.id,
          project_title: researchProject.title,
          research_question: researchProject.question,
          source_count: researchProject.sources.length,
          gap_count: researchProject.gaps.length,
          summary: researchProject.synthesis?.summary || "",
        },
        bi("研究综述", "Research synthesis"),
        researchProject.title
      );
      renderToday();
      setStatus(bi("证据综述已生成", "Evidence synthesis ready"), "saved");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  async function deleteResearchSource(sourceId) {
    if (!researchProject) return;
    const source = researchProject.sources.find((item) => item.id === sourceId);
    if (!source || !window.confirm(bi(`删除“${source.title}”？`, `Remove “${source.title}”?`))) return;
    try {
      const data = await api(`/api/research/source/${researchProject.id}/${sourceId}?lang=${lang()}`, {
        method: "DELETE",
      });
      if (data.code === -1) throw new Error(data.error);
      researchProject = data.project;
      selectedResearchSource = "";
      renderResearchAssistant();
      scheduleProactiveRefresh(700);
      setStatus(bi("来源已删除", "Source removed"), "saved");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function exportResearchDocument() {
    if (!researchProject?.review) {
      toast(bi("先生成证据综述", "Generate the evidence review first"), "error");
      return;
    }
    const button = $("#exportResearchButton");
    setBusy(button, true);
    setStatus(bi("正在撰写正式论文", "Drafting the formal manuscript"), "working");
    try {
      const prepared = await api("/api/research/manuscript", {
        method: "POST",
        body: {
          project_id: researchProject.id,
          lang: lang(),
        },
      });
      if (prepared.code === -1) throw new Error(prepared.error);
      researchProject = prepared.project;
      renderResearchAssistant();
      const exportFormat = $("#researchExportFormat").value;
      const link = document.createElement("a");
      link.href = `/api/research/export/${researchProject.id}?format=${encodeURIComponent(exportFormat)}`;
      link.download = `research_review.${exportFormat}`;
      link.click();
      setStatus(
        prepared.cached
          ? bi("论文已导出", "Manuscript exported")
          : bi("正式论文已生成并导出", "Formal manuscript generated and exported"),
        "saved"
      );
    } catch (error) {
      toast(error.message, "error");
      setStatus(bi("论文生成失败", "Manuscript generation failed"));
    } finally {
      setBusy(button, false);
    }
  }

  function bindResearch() {
    $("#newResearchProjectButton").addEventListener("click", () => {
      researchProject = null;
      selectedResearchSource = "";
      selectedResearchGap = "";
      $("#researchProjectTitle").value = "";
      $("#researchQuestion").value = "";
      $("#researchSourceText").value = "";
      renderResearchAssistant();
      $("#researchProjectTitle").focus();
    });
    $("#saveResearchProjectButton").addEventListener("click", async () => {
      const button = $("#saveResearchProjectButton");
      setBusy(button, true);
      try {
        await saveResearchProject(true);
      } catch (error) {
        toast(error.message, "error");
      } finally {
        setBusy(button, false);
      }
    });
    $("#addResearchSourceButton").addEventListener("click", () => {
      const text = $("#researchSourceText").value.trim();
      if (!text) {
        toast(bi("先粘贴论文内容", "Paste source text first"), "error");
        $("#researchSourceText").focus();
        return;
      }
      addResearchSource({ text });
    });
    $("#importResearchButton").addEventListener("click", () => $("#researchFileInput").click());
    $("#researchFileInput").addEventListener("change", async (event) => {
      const file = event.target.files?.[0];
      if (!file) return;
      try {
        const buffer = await file.arrayBuffer();
        await addResearchSource({
          file: true,
          filename: file.name,
          content_base64: arrayBufferToBase64(buffer),
        });
      } finally {
        event.target.value = "";
      }
    });
    $("#analyzeResearchButton").addEventListener("click", analyzeResearchProject);
    $("#exportResearchButton").addEventListener("click", exportResearchDocument);
    $("#openResearchMemoryButton").addEventListener("click", () => {
      memoryLibraryCategory = "research";
      memoryLibraryDateRange = "all";
      setView("memory");
    });
    $("#researchSourceList").addEventListener("click", (event) => {
      const button = event.target.closest("[data-delete-research-source]");
      if (button) deleteResearchSource(button.dataset.deleteResearchSource);
    });
    $("#researchMatrixRows").addEventListener("click", (event) => {
      const button = event.target.closest("[data-research-select]");
      if (!button) return;
      selectedResearchSource = selectedResearchSource === button.dataset.researchSelect
        ? ""
        : button.dataset.researchSelect;
      renderResearchAssistant();
    });
    $("#researchSynthesis").addEventListener("click", (event) => {
      const citation = event.target.closest("[data-research-citation]");
      if (citation) {
        selectedResearchSource = citation.dataset.researchCitation;
        renderResearchAssistant();
        $(".research-source-item.is-selected")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        return;
      }
      const bridge = event.target.closest("[data-research-bridge]");
      if (!bridge) return;
      const gap = (researchProject?.gaps || [])[selectedResearchGap === "" ? 0 : Number(selectedResearchGap)];
      const prompt = gap?.question || researchProject?.question || researchProject?.title || "";
      if (bridge.dataset.researchBridge === "practice") {
        practiceTrack = "defense";
        renderTracks();
        updateRolePanel();
        setView("practice");
      } else if (bridge.dataset.researchBridge === "data") {
        setView("data");
        if (prompt) $("#dataQuestion").value = prompt;
      } else {
        setView("plan");
        $("#planFormPanel").hidden = false;
        setPlanCreateMode("system");
        if (prompt) $("#goalTitle").value = prompt.slice(0, 120);
      }
    });
  }

  async function loadResearchProject() {
    try {
      const data = await api("/api/research/latest");
      researchProject = data.project || null;
      if (researchProject?.id && currentUser) {
        const brief = await api(`/api/research/memory/brief?project_id=${encodeURIComponent(researchProject.id)}`);
        researchProject.memory_brief = brief.brief || researchProject.memory_brief;
        researchProject.memory_impact = brief.memory_impact || researchProject.memory_impact;
      }
    } catch {
      researchProject = null;
    }
    renderResearchAssistant();
    scheduleProactiveRefresh(300);
  }

  // ASSETS / AUTH / PROFILE
  const TRACK_LABELS = {
    interview: { zh: "技术面试", en: "Technical interview" },
    defense: { zh: "学术答辩", en: "Academic defence" },
    workplace: { zh: "职场沟通", en: "Workplace communication" },
    relationship: { zh: "关系沟通", en: "Relationship communication" },
  };

  const RESEARCH_LABELS = {
    mechanism: { zh: "机制解释", en: "Mechanism" },
    evidence: { zh: "证据一致性", en: "Evidence" },
    method: { zh: "方法比较", en: "Method" },
    application: { zh: "应用转化", en: "Application" },
  };

  const DATA_LABELS = {
    compare: { zh: "分组对比", en: "Comparison" },
    trend: { zh: "趋势变化", en: "Trend" },
    anomaly: { zh: "异常定位", en: "Anomaly" },
    causal: { zh: "关系验证", en: "Relationship" },
  };

  function localizedLabel(labels, key) {
    return labels[key]?.[lang()] || labels[key]?.zh || "";
  }

  function updateProfileDisplay() {
    const profile = profileData();
    const name = displayName();
    const practiceScores = state.events
      .filter(
        (event) =>
          event.module === "practice" &&
          event.type === "practice_round" &&
          typeof event.payload?.score === "number"
      )
      .map((event) => event.payload.score);
    const practiceAverage = practiceScores.length
      ? Math.round(practiceScores.reduce((sum, value) => sum + value, 0) / practiceScores.length)
      : 0;
    const evidenceWins = state.events.filter((event) => event.type === "evidence_solved").length;
    paintAvatar($("#assetAvatar"), name, profile.avatar_data);
    $("#assetName").textContent = name;
    $("#profileMemoryId").textContent = personalId();
    const preferenceBits = [
      profile.preferences?.practice_track ? localizedLabel(TRACK_LABELS, profile.preferences.practice_track) : "",
      profile.preferences?.research_focus ? localizedLabel(RESEARCH_LABELS, profile.preferences.research_focus) : "",
    ].filter(Boolean);
    $("#assetSummary").textContent = profile.profession
      ? `${profile.profession}${profile.industry ? ` · ${profile.industry}` : ""}`
      : preferenceBits.join(" · ") || bi("建立你的个人记忆索引。", "Build your personal memory index.");
    const capabilityBars = (personalMemory?.capabilities || []).slice(0, 4);
    $("#profileMemoryBars").innerHTML = capabilityBars.length
      ? capabilityBars.map((item) => `
        <div class="profile-memory-bar">
          <span>${esc(item.label)}</span><i style="--score:${Number(item.score) || 0}%"></i><b>${Number(item.score) || 0}</b>
        </div>`).join("")
      : `<div class="profile-memory-bar"><span>${bi("记忆索引", "Memory index")}</span><i style="--score:0%"></i><b>—</b></div>`;
    $("#profileFacts").innerHTML = `
      <div><span>${bi("目标", "Goal")}</span> · ${esc(profile.focus_goal || bi("未填写", "Not set"))}</div>
      <div><span>${bi("阶段", "Stage")}</span> · ${esc(profile.career_stage || bi("未填写", "Not set"))}</div>
      <div><span>${bi("记忆检索", "Memory recall")}</span> · ${personalMemory?.recalled_memories?.length || 0}</div>
      <div><span>${bi("实战均分", "Practice average")}</span> · ${practiceAverage}</div>
      <div><span>${bi("证据局通关", "Evidence cases solved")}</span> · ${evidenceWins}</div>
      <div><span>${bi("已记录成果", "Saved events")}</span> · ${state.events.length}</div>
      <div><span>${bi("存储", "Storage")}</span> · ${currentUser ? bi("SQLite 账号", "SQLite account") : bi("当前浏览器", "This browser")}</div>`;
    updateAccount();
    updateEvidenceProfileNote();
  }

  function renderAssets() {
    updateProfileDisplay();
    const scores = state.events
      .filter((event) => ["practice", "evidence"].includes(event.module) && typeof event.payload?.score === "number")
      .slice(0, 16)
      .reverse();
    $("#assetChartEmpty").hidden = scores.length > 0;
    if (charts.assetTrend) charts.assetTrend.destroy();
    if (scores.length && typeof Chart !== "undefined") {
      charts.assetTrend = new Chart($("#assetTrend"), {
        type: "line",
        data: {
          labels: scores.map((event) => formatDate(event.createdAt)),
          datasets: [{
            data: scores.map((event) => event.payload.score),
            borderColor: "#5E88AA",
            backgroundColor: "rgba(10,92,255,.08)",
            fill: true,
            tension: 0.35,
            pointRadius: 3,
            pointBackgroundColor: "#111415",
            borderWidth: 2,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: { x: { grid: { display: false }, ticks: { color: "#6e777b", maxTicksLimit: 6 } }, y: { min: 0, max: 100, grid: { color: "rgba(17,20,21,.07)" }, ticks: { color: "#6e777b" } } },
        },
      });
    }
    renderAssetList();
  }

  function renderAssetList() {
    const query = $("#assetSearch").value.trim().toLowerCase();
    const items = state.events.filter((event) =>
      !query || `${event.title} ${event.summary} ${event.module}`.toLowerCase().includes(query)
    );
    const labels = {
      practice: bi("实战陪练", "Practice"),
      evidence: bi("证据局", "Evidence Court"),
      data: bi("数据画布", "Data"),
      research: bi("研究助手", "Research"),
      plan: bi("任务便签", "Task Notes"),
    };
    const groups = new Map();
    items.forEach((event) => {
      const module = labels[event.module] ? event.module : "other";
      if (!groups.has(module)) groups.set(module, []);
      groups.get(module).push(event);
    });
    const order = ["practice", "evidence", "data", "research", "plan", "other"];
    $("#assetList").innerHTML = items.length
      ? order.filter((module) => groups.has(module)).map((module) => {
        const groupItems = groups.get(module);
        const open = Boolean(query) || assetExpanded.has(module);
        const groupName = labels[module] || bi("其他成果", "Other outputs");
        return `
          <section class="asset-stack ${open ? "is-open" : ""}" data-asset-stack-group="${module}">
            <button class="asset-stack__head" type="button" data-asset-stack="${module}" aria-expanded="${open ? "true" : "false"}">
              <span class="asset-stack__icon"><svg aria-hidden="true"><use href="#icon-${moduleIconName(module)}"></use></svg></span>
              <span class="asset-stack__copy">
                <strong>${groupName}</strong>
                <small>${groupItems.length} ${bi("项成果", "outputs")} · ${formatDate(groupItems[0].createdAt, true)}</small>
              </span>
              <span class="asset-stack__toggle">${open ? bi("收起", "Collapse") : bi("展开", "Expand")}<svg aria-hidden="true"><use href="#icon-chevron-right"></use></svg></span>
            </button>
            <div class="asset-stack__body">
              ${groupItems.slice(0, 60).map((event) => `
                <article class="asset-item">
                  <strong>${esc(event.title)}</strong>
                  <p>${esc(event.summary || "")}<br>${formatDate(event.createdAt, true)}</p>
                </article>`).join("")}
            </div>
          </section>`;
      }).join("")
      : `<div class="asset-empty">${bi("还没有符合搜索条件的成果。", "No outputs match this search.")}</div>`;
  }

  function openProfileEditor() {
    const profile = profileData();
    const preferences = profile.preferences || {};
    pendingAvatarData = profile.avatar_data || "";
    $("#profileDisplayName").value = profile.display_name || "";
    $("#profileProfession").value = profile.profession || "";
    $("#profileIndustry").value = profile.industry || "";
    $("#profileCareerStage").value = profile.career_stage || "";
    $("#profileFocusGoal").value = profile.focus_goal || "";
    $("#profileInterests").value = preferences.interests || "";
    $("#profilePracticePreference").value = preferences.practice_track || "";
    $("#profileResearchPreference").value = preferences.research_focus || "mechanism";
    $("#profileDataPreference").value = preferences.data_focus || "compare";
    $("#profileMemoryPreference").value = preferences.memory_style || "balanced";
    $("#profileProactivityPreference").value = preferences.proactivity || "balanced";
    $("#profilePersonalId").textContent = personalId();
    paintAvatar($("#profileAvatarPreview"), displayName(), pendingAvatarData);
    $("#profileModal").hidden = false;
    $("#profileError").textContent = "";
  }

  function imageFileToAvatar(file) {
    return new Promise((resolve, reject) => {
      if (!file || !/^image\/(png|jpeg|webp)$/i.test(file.type)) {
        reject(new Error(bi("请选择 PNG、JPG 或 WebP 图片", "Choose a PNG, JPG, or WebP image")));
        return;
      }
      if (file.size > 5 * 1024 * 1024) {
        reject(new Error(bi("图片不能超过 5 MB", "Image must be under 5 MB")));
        return;
      }
      const image = new Image();
      const objectUrl = URL.createObjectURL(file);
      image.onload = () => {
        const size = 256;
        const canvas = document.createElement("canvas");
        canvas.width = size;
        canvas.height = size;
        const context = canvas.getContext("2d");
        const sourceSize = Math.min(image.width, image.height);
        const sourceX = (image.width - sourceSize) / 2;
        const sourceY = (image.height - sourceSize) / 2;
        context.drawImage(image, sourceX, sourceY, sourceSize, sourceSize, 0, 0, size, size);
        URL.revokeObjectURL(objectUrl);
        resolve(canvas.toDataURL("image/jpeg", 0.82));
      };
      image.onerror = () => {
        URL.revokeObjectURL(objectUrl);
        reject(new Error(bi("无法读取这张图片", "Could not read this image")));
      };
      image.src = objectUrl;
    });
  }

  async function saveProfile(event) {
    event.preventDefault();
    const profile = {
      display_name: $("#profileDisplayName").value.trim(),
      profession: $("#profileProfession").value.trim(),
      industry: $("#profileIndustry").value.trim(),
      career_stage: $("#profileCareerStage").value.trim(),
      focus_goal: $("#profileFocusGoal").value.trim(),
      avatar_data: pendingAvatarData,
      preferences: {
        practice_track: $("#profilePracticePreference").value,
        research_focus: $("#profileResearchPreference").value,
        data_focus: $("#profileDataPreference").value,
        memory_style: $("#profileMemoryPreference").value,
        proactivity: $("#profileProactivityPreference").value,
        interests: $("#profileInterests").value.trim(),
      },
    };
    try {
      if (currentUser) {
        const data = await api("/api/auth/profile", { method: "PUT", body: profile });
        if (data.code === -1) throw new Error(data.error);
        currentUser = data.user;
      } else {
        state.profile = profile;
        saveState();
      }
      await loadPersonalization();
      await Promise.all([loadAssistantStatus(), loadAssistantHistory()]);
      await loadProactiveInsights({ silent: true });
      updateProfileDisplay();
      renderAssets();
      $("#profileModal").hidden = true;
      toast(bi("记忆与偏好已更新", "Memory and preferences updated"), "success");
    } catch (error) {
      $("#profileError").textContent = error.message;
    }
  }

  async function refreshCaptcha() {
    $("#authCaptchaQuestion").textContent = "…";
    $("#authCaptchaAnswer").value = "";
    try {
      const data = await api("/api/auth/captcha");
      captchaChallenge = data.captcha;
      $("#authCaptchaQuestion").textContent = data.captcha.question;
    } catch {
      captchaChallenge = null;
      $("#authCaptchaQuestion").textContent = bi("加载失败", "Try again");
    }
  }

  function openAuth(mode = "login") {
    authMode = mode;
    $("#authModal").hidden = false;
    $("#authPasswordConfirmField").hidden = mode !== "register";
    $("#authCaptchaField").hidden = mode !== "register";
    $$("[data-auth-tab]").forEach((button) =>
      {
        const active = button.dataset.authTab === mode;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-selected", active ? "true" : "false");
      }
    );
    $("#authTitle").textContent =
      mode === "register"
        ? bi("创建 MindPile 账号", "Create a MindPile account")
        : bi("登录 MindPile", "Sign in to MindPile");
    $("#authSubmitButton").textContent =
      mode === "register"
        ? bi("创建账号", "Create account")
        : bi("登录", "Sign in");
    $("#authPassword").autocomplete = mode === "register" ? "new-password" : "current-password";
    $("#authPasswordConfirm").required = mode === "register";
    $("#authCaptchaAnswer").required = mode === "register";
    $("#authError").textContent = "";
    if (mode === "register") refreshCaptcha();
    setTimeout(() => $("#authUsername").focus(), 60);
  }

  async function submitAuth(event) {
    event.preventDefault();
    const button = $("#authSubmitButton");
    setBusy(button, true);
    try {
      const payload = {
        username: $("#authUsername").value.trim(),
        password: $("#authPassword").value,
        password_confirm: $("#authPasswordConfirm").value,
        captcha_id: captchaChallenge?.id || "",
        captcha_answer: $("#authCaptchaAnswer").value.trim(),
      };
      const path = authMode === "register" ? "/api/auth/register" : "/api/auth/login";
      const data = await api(path, { method: "POST", body: payload });
      if (data.code === -1) throw new Error(data.error);
      const guestEvents = state.eventOwner === "guest" && state.eventOwnerKnown
        ? state.events.slice()
        : [];
      currentUser = data.user;
      if (guestEvents.length) {
        await api("/api/auth/merge-guest", { method: "POST", body: { events: guestEvents } });
      }
      setEventOwner(currentUser.id);
      await pullEvents({ replace: true });
      $("#authModal").hidden = true;
      if (pendingAuthView) {
        const target = pendingAuthView;
        pendingAuthView = "";
        enterWorkspace(target);
      }
      await loadPersonalization();
      await Promise.all([loadAssistantStatus(), loadAssistantHistory()]);
      await loadProactiveInsights({ silent: true });
      updateProfileDisplay();
      renderAssets();
      toast(
        authMode === "register"
          ? bi("账号已创建", "Account created")
          : bi("已登录", "Signed in"),
        "success"
      );
      if (authMode === "register") openProfileEditor();
    } catch (error) {
      $("#authError").textContent = error.message;
      if (authMode === "register") refreshCaptcha();
    } finally {
      setBusy(button, false);
    }
  }

  async function pullEvents({ replace = false } = {}) {
    try {
      const data = await api("/api/events");
      if (data.code === -1) return;
      const incoming = data.events || [];
      if (replace) {
        state.events = incoming;
      } else {
        const byId = new Map();
        [...state.events, ...incoming].forEach((event) => byId.set(event.id, event));
        state.events = Array.from(byId.values());
      }
      state.events.sort((a, b) => new Date(b.createdAt) - new Date(a.createdAt));
      state.eventCache[String(state.eventOwner || "guest")] = state.events.slice(0, 800);
      saveState();
    } catch {}
  }

  async function logout() {
    await api("/api/auth/logout", { method: "POST", body: {} }).catch(() => {});
    setEventOwner("guest");
    currentUser = null;
    personalMemory = null;
    assistantMessages = [];
    assistantThreads = [];
    assistantCurrentThread = null;
    assistantLocateMessageId = "";
    assistantStatus = null;
    assistantMemoryRecords = [];
    assistantSavedTokens = 0;
    proactiveInsights = localProactiveInsights();
    toggleAccountMenu(false);
    closeMemoryPet();
    applyPersonalization();
    renderAssistantLogs();
    renderProactiveInsights();
    renderAssets();
    updateProfileDisplay();
    toast(bi("已退出登录，游客数据仍保留", "Signed out; guest data remains"));
  }

  async function loadUser() {
    const eventOwnerWasKnown = state.eventOwnerKnown;
    try {
      const data = await api("/api/auth/me");
      currentUser = data.user || null;
    } catch {
      currentUser = null;
    }
    if (currentUser) {
      if (!eventOwnerWasKnown) state.events = [];
      setEventOwner(currentUser.id);
      await pullEvents({ replace: true });
      await loadPersonalization();
      await Promise.all([loadAssistantStatus(), loadAssistantHistory()]);
      await loadProactiveInsights({ silent: true });
    } else {
      setEventOwner("guest", eventOwnerWasKnown ? null : []);
      assistantMessages = [];
      assistantThreads = [];
      assistantCurrentThread = null;
      assistantLocateMessageId = "";
      assistantStatus = null;
      assistantMemoryRecords = [];
      renderAssistantThreads();
      renderAssistantLogs();
      renderAssistantMemoryPanel();
      proactiveInsights = localProactiveInsights();
      renderProactiveInsights();
    }
    updateProfileDisplay();
  }

  function bindProfileAndAuth() {
    $("#accountButton").addEventListener("click", () => {
      if (currentUser) {
        toggleAccountMenu();
      } else {
        openAuth("login");
      }
    });
    $("[data-account-profile]").addEventListener("click", () => {
      toggleAccountMenu(false);
      openProfileEditor();
    });
    $("[data-account-logout]").addEventListener("click", logout);
    $("#editProfileButton").addEventListener("click", openProfileEditor);
    $("#profileForm").addEventListener("submit", saveProfile);
    $("#chooseAvatarButton").addEventListener("click", () => $("#avatarFileInput").click());
    $("#removeAvatarButton").addEventListener("click", () => {
      pendingAvatarData = "";
      paintAvatar($("#profileAvatarPreview"), displayName(), "");
    });
    $("#avatarFileInput").addEventListener("change", async (event) => {
      const file = event.target.files?.[0];
      if (!file) return;
      try {
        pendingAvatarData = await imageFileToAvatar(file);
        paintAvatar($("#profileAvatarPreview"), displayName(), pendingAvatarData);
      } catch (error) {
        $("#profileError").textContent = error.message;
      } finally {
        event.target.value = "";
      }
    });
    $$("[data-close-profile]").forEach((element) =>
      element.addEventListener("click", () => ($("#profileModal").hidden = true))
    );
    $$("[data-close-auth]").forEach((element) =>
      element.addEventListener("click", () => {
        pendingAuthView = "";
        $("#authModal").hidden = true;
      })
    );
    $$("[data-auth-tab]").forEach((button) =>
      button.addEventListener("click", () => openAuth(button.dataset.authTab))
    );
    $("#refreshCaptchaButton").addEventListener("click", refreshCaptcha);
    $("#authLaterButton").addEventListener("click", () => {
      pendingAuthView = "";
      $("#authModal").hidden = true;
    });
    $("#authForm").addEventListener("submit", submitAuth);
    $("#assetSearch").addEventListener("input", renderAssetList);
    $("#assetList").addEventListener("click", (event) => {
      const button = event.target.closest("[data-asset-stack]");
      if (!button) return;
      const module = button.dataset.assetStack;
      if (assetExpanded.has(module)) assetExpanded.delete(module);
      else assetExpanded.add(module);
      renderAssetList();
    });
    $("#memoryPetButton").addEventListener("click", () => {
      if (!petJustDragged) openMemoryPet();
    });
    $("#piloThreadToggleButton").addEventListener("click", () => togglePiloSidebar());
    $("#closePiloSidebarButton").addEventListener("click", () => togglePiloSidebar(false));
    $("#newPiloThreadButton").addEventListener("click", createPiloThread);
    $("#piloThreadSearchInput").addEventListener("input", (event) => {
      clearTimeout(assistantSearchTimer);
      const query = event.target.value;
      assistantSearchTimer = setTimeout(() => searchPiloThreads(query), 220);
    });
    $("#piloThreadList").addEventListener("click", (event) => {
      const button = event.target.closest("[data-pilo-thread]");
      if (!button) return;
      switchPiloThread(button.dataset.piloThread);
    });
    $("#piloThreadSearchResults").addEventListener("click", (event) => {
      const messageResult = event.target.closest("[data-pilo-search-message]");
      if (messageResult) {
        openMemoryPet(true);
        switchPiloThread(
          messageResult.dataset.piloSearchMessageThread,
          messageResult.dataset.piloSearchMessage
        );
        return;
      }
      const threadResult = event.target.closest("[data-pilo-search-thread]");
      if (threadResult) switchPiloThread(threadResult.dataset.piloSearchThread);
    });
    bindMemoryPetDragging();
    bindPetPanelResize();
    $("#expandMemoryCompanionButton").addEventListener("click", () => openMemoryPet(true));
    $("#memoryPetMaximizeButton").addEventListener("click", toggleMemoryPetMaximize);
    $$("[data-close-memory-pet]").forEach((element) => {
      element.addEventListener("click", closeMemoryPet);
    });
    $("#manageMemoryButton").addEventListener("click", () => {
      setView("memory");
    });
    $("#petOpenMemoryButton").addEventListener("click", () => {
      closeMemoryPet();
      if (!currentUser) {
        openAuth("login");
        return;
      }
      closeMemoryPet();
      setView("memory");
    });
    $("#assistantMemoryList").addEventListener("click", async (event) => {
      const editButton = event.target.closest("[data-edit-memory]");
      if (editButton) {
        const memory = assistantMemoryRecords.find((item) => String(item.id) === editButton.dataset.editMemory);
        const row = editButton.closest("[data-memory-item]");
        if (!memory || !row) return;
        row.classList.add("is-editing");
        row.innerHTML = `
          <form class="memory-core-edit">
            <label class="sr-only" for="memoryEditTitle">${bi("记忆标题", "Memory title")}</label>
            <input id="memoryEditTitle" name="title" value="${esc(memory.title)}" maxlength="120">
            <label class="sr-only" for="memoryEditContent">${bi("记忆内容", "Memory content")}</label>
            <textarea id="memoryEditContent" name="content" rows="3" maxlength="1200">${esc(memory.content)}</textarea>
            <div><button type="submit">${bi("保存", "Save")}</button><button type="button" data-cancel-memory-edit>${bi("取消", "Cancel")}</button></div>
          </form>`;
        row.querySelector("input")?.focus();
        row.querySelector("[data-cancel-memory-edit]")?.addEventListener("click", renderAssistantMemoryPanel);
        row.querySelector("form")?.addEventListener("submit", async (submitEvent) => {
          submitEvent.preventDefault();
          const form = submitEvent.currentTarget;
          try {
            const data = await api(`/api/assistant/memory/${encodeURIComponent(memory.id)}`, {
              method: "PATCH",
              body: {
                title: form.elements.title.value,
                content: form.elements.content.value,
              },
            });
            if (data.code === -1) throw new Error(data.error);
            await Promise.all([
              loadAssistantStatus(),
              loadPersonalization(),
              loadAssistantHistory(),
              loadPracticeRecommendations(),
            ]);
            toast(bi("记忆已更新", "Memory updated"), "success");
          } catch (error) {
            toast(error.message, "error");
          }
        });
        return;
      }
      const button = event.target.closest("[data-delete-memory]");
      if (!button) return;
      try {
        const data = await api(`/api/assistant/memory/${encodeURIComponent(button.dataset.deleteMemory)}`, {
          method: "DELETE",
        });
        if (data.code === -1) throw new Error(data.error);
        await Promise.all([loadAssistantStatus(), loadPersonalization(), loadAssistantHistory(), loadPracticeRecommendations()]);
        await loadProactiveInsights({ silent: true });
        toast(bi("记忆已移除", "Memory removed"), "success");
      } catch (error) {
        toast(error.message, "error");
      }
    });
    $$("[data-assistant-form]").forEach((form) => {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        const input = form.querySelector("[data-assistant-input]");
        sendAssistantMessage(input?.value || "", form.dataset.assistantForm);
      });
    });
    $$("[data-assistant-input]").forEach((input) => {
      input.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.shiftKey) return;
        event.preventDefault();
        input.closest("[data-assistant-form]")?.requestSubmit();
      });
    });
    $$("[data-assistant-prompt]").forEach((button) => {
      button.addEventListener("click", () => {
        const form = button.closest(".memory-chat-panel, .memory-pet-panel")?.querySelector("[data-assistant-form]");
        sendAssistantMessage(button.dataset.assistantPrompt || "", form?.dataset.assistantForm || "today");
      });
    });
    $$("[data-assistant-log]").forEach((log) => {
      log.addEventListener("click", (event) => {
        const analysisChoice = event.target.closest("[data-assistant-analysis]");
        if (analysisChoice) {
          const analysis = dataAnalysisHistory.find(
            (item) => item.id === analysisChoice.dataset.assistantAnalysis
          ) || { id: analysisChoice.dataset.assistantAnalysis, label: analysisChoice.innerText.trim() };
          setDataAnalysisSelection([analysis]);
          renderDataAnalysisHistory();
          const form = analysisChoice.closest(".memory-chat-panel, .memory-pet-panel")?.querySelector("[data-assistant-form]");
          sendAssistantMessage(
            analysisChoice.dataset.assistantQuery || bi("详细解释这次分析。", "Explain this analysis."),
            form?.dataset.assistantForm || "today"
          );
          return;
        }
        const action = event.target.closest("[data-assistant-action]");
        if (action) {
          executeAssistantAction(action);
          return;
        }
        const rating = event.target.closest("[data-assistant-rating]");
        if (rating) rateAssistantMessage(rating);
      });
    });
    $("#exportReportButton").addEventListener("click", exportReport);
    $("#refreshProactiveButton").addEventListener("click", () =>
      loadProactiveInsights()
    );
    $("#proactiveGrid").addEventListener("click", (event) => {
      const openButton = event.target.closest("[data-proactive-open]");
      if (openButton) {
        const insight = proactiveInsights.find(
          (item) => item.id === openButton.dataset.proactiveOpen
        );
        executeProactiveInsight(insight);
        return;
      }
      const dismissButton = event.target.closest("[data-proactive-dismiss]");
      if (!dismissButton) return;
      const insight = proactiveInsights.find(
        (item) => item.id === dismissButton.dataset.proactiveDismiss
      );
      if (!insight) return;
      recordProactiveFeedback(insight, "dismissed");
      removeProactiveInsight(insight.id);
      setStatus(bi("这条主动提醒已稍后处理", "This proactive insight was deferred"), "saved");
    });
    document.addEventListener("pointerdown", (event) => {
      if (!$("#accountMenu").contains(event.target) && !$("#accountButton").contains(event.target)) {
        toggleAccountMenu(false);
      }
    });
    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      closeEvidence();
      pendingAuthView = "";
      $("#authModal").hidden = true;
      $("#profileModal").hidden = true;
      closeMemoryPet();
      toggleAccountMenu(false);
    });
  }

  async function exportReport() {
    const button = $("#exportReportButton");
    setBusy(button, true);
    try {
      const response = await fetch("/api/report/pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          events: state.events,
          profile_name: displayName(),
          lang: lang(),
          demo: false,
        }),
      });
      if (!response.ok) throw new Error(await response.text());
      const blob = await response.blob();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "mindpile_profile_report.pdf";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 2000);
      toast(bi("PDF 已生成", "PDF generated"), "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function bindInteractions() {
    $("#languageButton").addEventListener("click", () =>
      setLanguage(lang() === "zh" ? "en" : "zh")
    );
    $("#todayCarouselPause")?.addEventListener("click", () => {
      todayCarouselPaused = !todayCarouselPaused;
      if (todayCarouselPaused) stopTodayCarousel();
      else startTodayCarousel();
      updateTodayCarouselPauseButton();
    });
    $("#todayNotePrev")?.addEventListener("click", () => {
      if (!todayCarouselItems.length) return;
      todayCarouselIndex =
        (todayCarouselIndex - 1 + todayCarouselItems.length) % todayCarouselItems.length;
      renderTodayNotes();
    });
    $("#todayNoteNext")?.addEventListener("click", () => {
      if (!todayCarouselItems.length) return;
      todayCarouselIndex = (todayCarouselIndex + 1) % todayCarouselItems.length;
      renderTodayNotes();
    });
    $("#todayNoteStage")?.addEventListener("click", (event) => {
      const note = event.target.closest("[data-note-index]");
      if (!note) return;
      const nextIndex = Number(note.dataset.noteIndex);
      if (!Number.isInteger(nextIndex) || nextIndex === todayCarouselIndex) return;
      todayCarouselIndex = nextIndex;
      renderTodayNotes();
    });
    $("#todayNoteDots")?.addEventListener("click", (event) => {
      const dot = event.target.closest("[data-note-dot]");
      if (!dot) return;
      todayCarouselIndex = Number(dot.dataset.noteDot) || 0;
      renderTodayNotes();
    });
    const todayCarousel = $("#todayNoteCarousel");
    todayCarousel?.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key) || !todayCarouselItems.length) return;
      event.preventDefault();
      const direction = event.key === "ArrowRight" ? 1 : -1;
      todayCarouselIndex =
        (todayCarouselIndex + direction + todayCarouselItems.length) % todayCarouselItems.length;
      renderTodayNotes();
    });
    todayCarousel?.addEventListener("pointerenter", () => {
      todayCarouselHovered = true;
      stopTodayCarousel();
    });
    todayCarousel?.addEventListener("pointerleave", () => {
      todayCarouselHovered = false;
      startTodayCarousel();
    });
    todayCarousel?.addEventListener("focusin", () => {
      todayCarouselHovered = true;
      stopTodayCarousel();
    });
    todayCarousel?.addEventListener("focusout", (event) => {
      if (todayCarousel.contains(event.relatedTarget)) return;
      todayCarouselHovered = false;
      startTodayCarousel();
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        stopTodayCarousel();
        stopPracticeParticles();
      } else {
        startTodayCarousel();
        startPracticeParticles();
      }
    });
    $("#nextActionButton").addEventListener("click", () => {
      const target = $("#nextActionButton").dataset.targetView || "practice";
      setView(target);
    });
    document.addEventListener("pointermove", (event) => {
      if (document.body.classList.contains("landing-active")) {
        const x = event.clientX / Math.max(innerWidth, 1) - 0.5;
        const y = event.clientY / Math.max(innerHeight, 1) - 0.5;
        const depth = $("#landingDepthText");
        depth?.style.setProperty("--landing-rx", `${(-y * 4).toFixed(2)}deg`);
        depth?.style.setProperty("--landing-ry", `${(x * 6).toFixed(2)}deg`);
      }
      $$(".spotlight-card").forEach((card) => {
        const rect = card.getBoundingClientRect();
        card.style.setProperty("--mouse-x", `${event.clientX - rect.left}px`);
        card.style.setProperty("--mouse-y", `${event.clientY - rect.top}px`);
      });
    });
  }

  function celebrate(count = 70) {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const canvas = $("#confettiCanvas");
    const context = canvas.getContext("2d");
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = window.innerWidth * ratio;
    canvas.height = window.innerHeight * ratio;
    canvas.style.width = `${window.innerWidth}px`;
    canvas.style.height = `${window.innerHeight}px`;
    context.scale(ratio, ratio);
    const palette = ["#82AED5", "#111415", "#78920F", "#AD7540", "#C7473D", "#DDFE29"];
    const particles = Array.from({ length: count }, () => ({
      x: innerWidth * (0.34 + Math.random() * 0.32),
      y: innerHeight * (0.25 + Math.random() * 0.22),
      vx: (Math.random() - 0.5) * 8,
      vy: -Math.random() * 8 - 2,
      life: 1,
      color: palette[Math.floor(Math.random() * palette.length)],
      size: 2 + Math.random() * 2.6,
    }));
    const start = performance.now();
    const frame = (time) => {
      context.clearRect(0, 0, innerWidth, innerHeight);
      particles.forEach((particle) => {
        particle.x += particle.vx;
        particle.y += particle.vy;
        particle.vy += 0.12;
        particle.life -= 0.012;
        context.globalAlpha = Math.max(0, particle.life);
        context.fillStyle = particle.color;
        context.beginPath();
        context.arc(particle.x, particle.y, particle.size, 0, Math.PI * 2);
        context.fill();
      });
      context.globalAlpha = 1;
      if (time - start < 1400) requestAnimationFrame(frame);
      else context.clearRect(0, 0, innerWidth, innerHeight);
    };
    requestAnimationFrame(frame);
  }

  async function init() {
    document.body.classList.add("landing-active");
    hydrateLandingDepth();
    localizeStatic();
    bindLanding();
    bindNavigation();
    bindMemoryLibrary();
    bindPractice();
    bindData();
    bindEvidence();
    bindPlan();
    bindResearch();
    bindProfileAndAuth();
    bindInteractions();
    await loadUser();
    await Promise.all([loadPlatform(), loadTechCatalog()]);
    renderTracks();
    renderToday();
    renderPlan();
    await loadResearchProject();
    renderAssets();
    const initial = ["today", "memory", "practice", "data", "plan", "research", "assets"].includes(location.hash.slice(1))
      ? location.hash.slice(1)
      : state.lastView || "today";
    setView(initial, false);
    setStatus(bi("准备就绪", "Ready"));
    window.setInterval(() => {
      if (!document.hidden && currentUser) {
        loadProactiveInsights({ silent: true });
      }
    }, 15 * 60 * 1000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && currentUser) {
        scheduleProactiveRefresh(900);
      }
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
