const get = id => document.getElementById(id);
const fields = ['player', 'date', 'time', 'description'];
let platform = 'Wargaming Game Center';
let map = '';
let vehicle = '';
let manualDescription = false;
let loaded = false;
let panel = get('report-panel');
let originalDraft;
let texts;
let remember = false;
let historyRevision = null;
let historyLoadingTimer = null;
let historyPage = 1;
let settingsRevision = null;
let savedNoticeTimer = null;
let managerAccount;
let currentLanguage;
let windowDrag = null;
let windowPosition = null;
let templateDefaults;
const templateFields = {drowningTemplate: 'drowning-template', blockingTemplate: 'blocking-template', crashTemplate: 'crash-template'};

function isBlockingReport() {
    return originalDraft.category === 'blocking';
}

function command(name, args) {
    const target = window.model[name];
    if (typeof target === 'function') {
        target.call(window.model, args || {});
    } else {
        target.value.call(target, args || {});
    }
}

function localize(language, translations) {
    texts = translations;
    document.documentElement.lang = language.replace('_', '-');
    document.querySelectorAll('[data-i18n]').forEach(element => {
        element.textContent = texts[element.getAttribute('data-i18n')];
    });
    document.querySelectorAll('[data-i18n-aria]').forEach(element => {
        element.setAttribute('aria-label', texts[element.getAttribute('data-i18n-aria')]);
    });
}

function interpolate(key, values) {
    return texts[key].replace(/\{(\w+)\}/g, (_, field) => values[field]);
}

function updateDescription() {
    if (manualDescription) return;
    const player = get('player').value.trim();
    const time = get('time').value.trim();
    let prefix = originalDraft.category === 'crash' ? 'crash' : 'description';
    if (isBlockingReport()) prefix = 'blocking';
    else if (originalDraft.timeMode === 'countdown') prefix += 'Remaining';
    const key = prefix + (vehicle ? 'WithVehicle' : 'WithoutVehicle');
    const values = {player, time, vehicle, map};
    const template = originalDraft.template || texts[key];
    get('description').value = template.replace(/\{(player|time|vehicle|map)\}/g, (_, field) => values[field]);
}

function choosePlatform(value) {
    platform = value;
    document.querySelectorAll('[data-platform]').forEach(button => {
        const selected = button.getAttribute('data-platform') === platform;
        button.classList.toggle('selected', selected);
        button.setAttribute('aria-pressed', String(selected));
    });
}

function showPanel(id, title) {
    panel.style.display = 'none';
    panel = get(id);
    panel.style.display = id === 'login-panel' ? 'flex' : 'block';
    panel.style.visibility = 'visible';
    document.title = title;
}

function setRemember(value) {
    remember = value;
    setChecked(get('remember'), value);
}

function setSessionBusy(busy) {
    ['remember', 'login-start', 'login-logout'].forEach(id => { get(id).disabled = busy; });
}

function toggleRemember() {
    if (!loaded || get('remember').disabled) return;
    if (managerAccount.expired || !['temporary', 'remembered'].includes(managerAccount.session)) {
        setRemember(!remember);
        return;
    }
    setSessionBusy(true);
    command('onRemember', {remember: remember ? 'no' : 'yes'});
}

function setChecked(button, checked) {
    button.setAttribute('aria-checked', String(checked));
    button.classList.toggle('checked', checked);
}

function isChecked(id) {
    return get(id).getAttribute('aria-checked') === 'true';
}

function currentTemplateDefaults() {
    return {
        drowningTemplate: isChecked('countdown-time') ? texts.descriptionRemainingWithVehicle : texts.descriptionWithVehicle,
        crashTemplate: isChecked('countdown-time') ? texts.crashRemainingWithVehicle : texts.crashWithVehicle,
        blockingTemplate: texts.blockingWithVehicle
    };
}

function showPreferences(preferences) {
    setChecked(get('countdown-time'), preferences.countdownTime);
    setChecked(get('auto-artillery-draft'), preferences.autoArtilleryDraft);
    templateDefaults = currentTemplateDefaults();
    Object.keys(templateFields).forEach(key => {
        get(templateFields[key]).value = preferences[key] || templateDefaults[key];
    });
}

function refreshTemplateDefaults() {
    const updated = currentTemplateDefaults();
    Object.keys(templateFields).forEach(key => {
        const editor = get(templateFields[key]);
        if (editor.value === templateDefaults[key]) editor.value = updated[key];
    });
    templateDefaults = updated;
}

function savePreferences() {
    if (!loaded || panel.id !== 'login-panel') return;
    dismissSavedNotice();
    const preferences = {countdownTime: isChecked('countdown-time'), autoArtilleryDraft: isChecked('auto-artillery-draft')};
    Object.keys(templateFields).forEach(key => {
        const value = get(templateFields[key]).value.trim();
        preferences[key] = value === templateDefaults[key] ? '' : value;
    });
    command('onSavePreferences', {preferences: JSON.stringify(preferences)});
}

function timeReminder() {
    return originalDraft.timeMode === 'countdown' ? texts.remainingTimeRequired : texts.blockingTimeRequired;
}

function showManagerAccount(data) {
    const session = data.session || 'signedOut';
    const available = !data.expired && (session === 'remembered' || session === 'temporary');
    const signedIn = available && data.verified && !data.sessionProblem;
    const stateLabels = {
        remembered: texts.sessionRemembered,
        temporary: texts.sessionTemporary,
        signedOut: texts.sessionSignedOut,
        expired: texts.sessionRequired
    };
    const status = signedIn ? texts.statusSignedIn : (available ? texts.sessionPending : texts.statusSignedOut);
    get('login-status').textContent = texts[data.notice] || status;
    get('login-session').classList.toggle('signed-in', signedIn);
    const detail = texts[data.sessionProblem] || (available && !signedIn ? texts.sessionCheck : stateLabels[session]);
    get('login-message').textContent = data.expired ? texts.sessionExpired : detail;
    get('login-logout').style.display = session === 'signedOut' ? 'none' : '';
    get('login-later').textContent = data.startup ? texts.later : texts.close;
}

function showCurrentLanguage(language) {
    currentLanguage = language;
    const name = get('language-current');
    name.textContent = texts.languageName;
    name.lang = language;
    get('language-options').querySelectorAll('button').forEach(button => {
        const code = button.getAttribute('data-language');
        button.setAttribute('aria-pressed', String(code === language));
    });
}

function toggleLanguageList(show) {
    get('language-button').setAttribute('aria-expanded', String(show));
    get('language-options').style.display = show ? 'block' : 'none';
}

function scrollViewportHeight(container) {
    if (container.clientHeight || container.tagName !== 'TEXTAREA') return container.clientHeight;
    // Gameface reports zero clientHeight for these editors and measures only their text.
    const style = window.getComputedStyle(container);
    const insets = ['padding-top', 'padding-bottom', 'border-top-width', 'border-bottom-width']
        .reduce((sum, property) => sum + (parseFloat(style.getPropertyValue(property)) || 0), 0);
    return container.getBoundingClientRect().height - insets;
}

function enableWheelScroll(container, pixelsPerStep, content) {
    container.addEventListener('wheel', event => {
        const height = scrollViewportHeight(container);
        const contentHeight = content ? content.getBoundingClientRect().height : container.scrollHeight;
        const max = contentHeight - height;
        if (!event.deltaY || event.ctrlKey || max <= 0 || !height) return;
        event.preventDefault();
        event.stopPropagation();
        // Gameface sends a positive delta when the wheel is rolled up.
        const step = pixelsPerStep || Math.min(160, Math.round(height * 0.8));
        const offset = event.deltaY > 0 ? -step : step;
        container.scrollTop = Math.max(0, Math.min(max, container.scrollTop + offset));
    });
}

function populateLanguages(languages) {
    const list = get('language-options-list');
    languages.forEach(language => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'language-choice';
        button.setAttribute('data-language', language.code);
        button.textContent = language.name;
        button.lang = language.code;
        button.addEventListener('click', () => {
            toggleLanguageList(false);
            get('language-button').focus();
            if (language.code !== currentLanguage) command('onLanguage', {language: language.code});
        });
        list.appendChild(button);
    });
}

function cancel() {
    stopHistoryLoading();
    dismissSavedNotice();
    endWindowDrag();
    if (loaded) command('onCancel');
}

function modelText(key) {
    const entry = window.model && window.model[key];
    return typeof entry === 'string' ? entry : entry && entry.value;
}

function initialDraft() {
    if (loaded) return;
    const raw = modelText('draft');
    if (!raw) return;
    const {language, texts: translations, ...data} = JSON.parse(raw);
    localize(language, translations);
    if (data.kind === 'about') {
        document.querySelectorAll('[data-support-link]').forEach(button => {
            const target = button.getAttribute('data-support-link');
            button.querySelector('.about-link-url').textContent = data.supportLinks[target];
        });
        showPanel('about-panel', texts.managerTitle);
        get('about-close').focus();
    } else if (data.kind === 'login') {
        managerAccount = data;
        showManagerAccount(data);
        setRemember(data.session === 'remembered' && !data.expired);
        populateLanguages(data.languages || []);
        showCurrentLanguage(language);
        showPreferences(data.preferences);
        showPanel('login-panel', texts.managerTitle);
    } else {
        originalDraft = data;
        manualDescription = data.descriptionEdited === true;
        fields.forEach(field => { get(field).value = data[field] || ''; });
        map = data.map;
        vehicle = (data.vehicle || '').trim();
        choosePlatform(data.platform);
        updateDescription();
        if (data.timeMode === 'countdown') get('time-label').textContent = texts.timeRemaining;
        const replayState = get('replay-state');
        replayState.textContent = data.waiting ? texts.pendingReplay : (data.partial ? texts.replayPartial : texts.replayReady);
        replayState.classList.toggle('ready', !data.waiting && !data.partial);
        get('file').style.display = data.waiting ? 'none' : 'block';
        if (!data.waiting) get('file').textContent = interpolate('attachment', {file: data.replay});
        if (data.waiting || data.partial) {
            get('defer-send').style.display = 'block';
            get('defer-hint').style.display = 'block';
            if (data.waiting) get('send').style.display = 'none';
        }
        const title = {blocking: texts.blockingTitle, crash: texts.crashTitle, drowning: texts.reportTitle}[data.category];
        get('title').textContent = title;
        document.title = title;
        if (isBlockingReport() || !data.time) {
            const reminder = get('time-hint');
            reminder.textContent = data.timeSuggested ? texts.battleBlockingTime : timeReminder();
            reminder.style.display = 'block';
            get('time').setAttribute('aria-describedby', 'time-hint');
            get('time').required = true;
        }
    }
    panel.style.visibility = 'visible';
    enableWindowDrag();
    loaded = true;
    requestAnimationFrame(() => requestAnimationFrame(sizeWindow));
}

function enableWindowDrag() {
    const header = panel.querySelector('header');
    const title = header.querySelector('h1');
    header.addEventListener('mousedown', event => {
        if (event.button !== 0 || (event.target !== header && event.target !== title)) return;
        const pointer = viewEnv.getMouseGlobalPositionPx();
        const origin = viewEnv.getViewGlobalPositionRem();
        const screen = viewEnv.getClientSizePx();
        const view = viewEnv.getViewSizePx();
        windowDrag = {
            offsetX: pointer.x - viewEnv.remToPx(origin.x),
            offsetY: pointer.y - viewEnv.remToPx(origin.y),
            maxX: Math.max(0, screen.width - view.width),
            maxY: Math.max(0, screen.height - view.height),
            framePending: false,
        };
        viewEnv.setTrackMouseOnStage(true);
        event.preventDefault();
    });
    window.addEventListener('mousemove', scheduleWindowMove);
    window.addEventListener('mouseup', finishWindowDrag);
    window.addEventListener('blur', endWindowDrag);
    engine.on('mousemove', scheduleWindowMove);
    engine.on('mouseup', finishWindowDrag);
    engine.on('clientMinimized', endWindowDrag);
}

function scheduleWindowMove() {
    const drag = windowDrag;
    if (!drag || drag.framePending) return;
    drag.framePending = true;
    requestAnimationFrame(() => {
        if (windowDrag !== drag) return;
        moveToPointer(drag);
    });
}

function moveToPointer(drag) {
    drag.framePending = false;
    const pointer = viewEnv.getMouseGlobalPositionPx();
    const x = Math.round(Math.max(0, Math.min(drag.maxX, pointer.x - drag.offsetX)));
    const y = Math.round(Math.max(0, Math.min(drag.maxY, pointer.y - drag.offsetY)));
    windowPosition = {x, y};
    command('onMoveWindow', {x, y});
}

function finishWindowDrag() {
    if (windowDrag && windowDrag.framePending) moveToPointer(windowDrag);
    endWindowDrag();
}

function endWindowDrag() {
    if (!windowDrag) return;
    windowDrag = null;
    viewEnv.setTrackMouseOnStage(false);
}

const managerTabs = ['account', 'history', 'settings'];

function stopHistoryLoading() {
    if (historyLoadingTimer !== null) clearTimeout(historyLoadingTimer);
    historyLoadingTimer = null;
}

function selectManagerTab(tab) {
    if (!loaded || panel.id !== 'login-panel') return;
    if (get('manager-' + tab + '-tab').getAttribute('aria-selected') === 'true') return;
    dismissSavedNotice();
    stopHistoryLoading();
    toggleLanguageList(false);
    panel.classList.toggle('history-open', tab === 'history');
    panel.classList.toggle('settings-open', tab === 'settings');
    managerTabs.forEach(name => get('manager-' + name + '-tab').setAttribute('aria-selected', String(name === tab)));
    if (tab === 'history') {
        get('history-pages').style.display = 'none';
        get('history-list').style.display = 'none';
        get('history-status').textContent = '';
        // Avoid flashing a loading message for a page already cached in the garage.
        historyLoadingTimer = setTimeout(() => {
            historyLoadingTimer = null;
            get('history-status').textContent = texts.historyLoading;
        }, 100);
        command('onHistory');
    }
}

function dismissSavedNotice() {
    if (savedNoticeTimer === null) return;
    clearTimeout(savedNoticeTimer);
    savedNoticeTimer = null;
    const status = get('settings-status');
    status.textContent = '';
    status.classList.remove('saved');
}

function updateSettings() {
    if (!loaded) return;
    const raw = modelText('settings');
    if (!raw) return;
    const data = JSON.parse(raw);
    if (data.revision === settingsRevision) return;
    settingsRevision = data.revision;
    if (panel.id !== 'login-panel') {
        if (data.error) {
            get('feedback').textContent = texts[data.error];
            get('send').disabled = false;
            get('defer-send').disabled = false;
            requestAnimationFrame(sizeWindow);
        }
        return;
    }
    if (data.session) {
        managerAccount.session = data.session;
        managerAccount.notice = data.error || null;
        setRemember(data.session === 'remembered');
        setSessionBusy(false);
        showManagerAccount(managerAccount);
        return;
    }
    if (data.language && data.language !== currentLanguage) {
        localize(data.language, data.texts);
        showCurrentLanguage(data.language);
        showManagerAccount(managerAccount);
        refreshTemplateDefaults();
        document.title = texts.managerTitle;
    }
    if (data.preferences) showPreferences(data.preferences);
    dismissSavedNotice();
    const status = get('settings-status');
    if (!data.error && data.notice === 'settingsSaved') {
        if (!panel.classList.contains('settings-open')) return;
        status.classList.add('saved');
        savedNoticeTimer = setTimeout(dismissSavedNotice, 2000);
    }
    status.textContent = texts[data.error || data.notice] || '';
}

function updateHistory() {
    if (!loaded || panel.id !== 'login-panel') return;
    const raw = modelText('history');
    if (!raw) return;
    const data = JSON.parse(raw);
    if (data.revision === historyRevision) return;
    historyRevision = data.revision;
    stopHistoryLoading();
    if (!panel.classList.contains('history-open')) return;
    historyPage = data.page || 1;
    get('history-pages').style.display = data.pages > 1 ? 'flex' : 'none';
    get('history-prev').disabled = historyPage <= 1;
    get('history-next').disabled = historyPage >= data.pages;
    get('history-page').textContent = historyPage + ' / ' + (data.pages || 1);
    const reports = data.reports || [];
    get('history-status').textContent = data.error ? texts.historyError : (reports.length ? '' : texts.historyEmpty);
    get('history-list').style.display = reports.length ? '' : 'none';
    const rows = get('history-rows');
    rows.textContent = '';
    reports.forEach(report => {
        const row = document.createElement('div');
        row.className = 'history-row';
        row.setAttribute('role', 'row');
        const reason = {blocking: texts.historyBlocking, crash: texts.historyCrash, drowning: texts.historyDrowning}[report.category];
        if (report.ticketId) {
            row.classList.add('linked-report');
            row.tabIndex = 0;
            row.addEventListener('keydown', event => {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    if (!event.repeat) row.click();
                }
            });
            row.addEventListener('click', () => command('onSupportLink', {target: 'ticket', ticketId: report.ticketId}));
        }
        [report.sentAt.slice(0, 10), report.player, report.vehicle, reason, report.map].forEach(value => {
            const cell = document.createElement('div');
            cell.setAttribute('role', 'cell');
            cell.textContent = value || '—';
            cell.title = cell.textContent;
            row.appendChild(cell);
        });
        rows.appendChild(row);
    });
}

function sizeWindow() {
    if (panel.id === 'about-panel') {
        const available = viewEnv.getClientSizePx().height - 150;
        get('about-body').style.maxHeight = Math.max(100, Math.min(560, available)) + 'px';
    }
    const frame = panel.getBoundingClientRect();
    viewEnv.resizeViewPx(Math.ceil(frame.width), Math.ceil(frame.height));
    requestAnimationFrame(() => {
        if (!windowPosition) {
            command('onReady');
            return;
        }
        // Keep a dragged form in place when a validation message changes its height.
        const screen = viewEnv.getClientSizePx();
        const view = viewEnv.getViewSizePx();
        windowPosition.x = Math.max(0, Math.min(windowPosition.x, screen.width - view.width));
        windowPosition.y = Math.max(0, Math.min(windowPosition.y, screen.height - view.height));
        command('onMoveWindow', windowPosition);
    });
}

function validDate(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    const parsed = new Date(value + 'T00:00:00');
    if (isNaN(parsed.getTime())) return false;
    const [year, month, day] = value.split('-').map(Number);
    return parsed.getFullYear() === year && parsed.getMonth() + 1 === month &&
        parsed.getDate() === day && parsed <= new Date();
}

function updateIncidentDate() {
    const time = get('time').value.trim();
    if (!originalDraft || !originalDraft.started || !/^[0-9]{1,2}:[0-5][0-9]$/.test(time)) return false;
    const parts = time.split(':').map(Number);
    const period = originalDraft.battleDuration || (originalDraft.battleType === 27 ? 3600 : 900);
    const seconds = parts[0] * 60 + parts[1];
    const elapsed = originalDraft.timeMode === 'countdown' ? period - seconds : seconds;
    if (elapsed < 0 || elapsed > period || elapsed > (originalDraft.actualDuration || period)) return false;
    const started = Date.parse(originalDraft.started + 'Z');
    if (isNaN(started)) return false;
    get('date').value = new Date(started + elapsed * 1000).toISOString().slice(0, 10);
    return true;
}

function send(defer) {
    if (!loaded || get('send').disabled || (originalDraft.waiting && !defer)) return;
    const validTime = updateIncidentDate();
    const draft = Object.assign({}, originalDraft, { platform, descriptionEdited: manualDescription });
    fields.forEach(field => { draft[field] = get(field).value.trim(); });
    if (isBlockingReport() && !validTime) {
        get('time').setAttribute('aria-invalid', 'true');
        get('time-hint').textContent = timeReminder();
        get('time-hint').classList.add('invalid');
        get('feedback').textContent = '';
        get('time').focus();
        requestAnimationFrame(sizeWindow);
        return;
    }
    if (!draft.player || !draft.description || draft.description.length > 4000 || !validTime || !validDate(draft.date)) {
        get('feedback').textContent = texts.invalidDraft;
        requestAnimationFrame(sizeWindow);
        return;
    }
    get('send').disabled = true;
    get('defer-send').disabled = true;
    command('onSend', { draft: JSON.stringify(draft), defer: defer ? 'yes' : 'no' });
}

fields.forEach(id => {
    const field = get(id);
    field.addEventListener('focus', () => {
        requestAnimationFrame(() => {
            if (document.activeElement === field) field.select();
        });
    });
});
get('player').addEventListener('input', updateDescription);
get('time').addEventListener('input', () => {
    updateIncidentDate();
    updateDescription();
    if (get('time').hasAttribute('aria-invalid')) {
        get('time').removeAttribute('aria-invalid');
        get('time-hint').classList.remove('invalid');
    }
});
get('description').addEventListener('input', () => { manualDescription = true; });
document.querySelectorAll('[data-platform]').forEach(button => {
    button.addEventListener('click', () => choosePlatform(button.getAttribute('data-platform')));
});
get('report').addEventListener('submit', event => event.preventDefault());
get('send').addEventListener('click', () => send(false));
get('defer-send').addEventListener('click', () => send(true));
get('close').addEventListener('click', cancel);
get('cancel').addEventListener('click', cancel);
get('login-close').addEventListener('click', cancel);
get('login-later').addEventListener('click', cancel);
get('login-about').addEventListener('click', () => { if (loaded) command('onAbout'); });
get('history-prev').addEventListener('click', () => command('onHistory', {page: historyPage - 1}));
get('history-next').addEventListener('click', () => command('onHistory', {page: historyPage + 1}));
managerTabs.forEach(tab => get('manager-' + tab + '-tab').addEventListener('click', () => selectManagerTab(tab)));
get('language-button').addEventListener('click', () => {
    toggleLanguageList(get('language-button').getAttribute('aria-expanded') !== 'true');
});
enableWheelScroll(get('language-options'), 80, get('language-options-list'));
enableWheelScroll(get('about-body'));
document.addEventListener('mousedown', event => {
    if (get('language-button').getAttribute('aria-expanded') === 'true' &&
        !get('language-button').contains(event.target) && !get('language-options').contains(event.target)) {
        toggleLanguageList(false);
    }
});
get('countdown-time').addEventListener('click', () => {
    dismissSavedNotice();
    setChecked(get('countdown-time'), !isChecked('countdown-time'));
    refreshTemplateDefaults();
});
get('auto-artillery-draft').addEventListener('click', () => {
    dismissSavedNotice();
    setChecked(get('auto-artillery-draft'), !isChecked('auto-artillery-draft'));
});
Object.keys(templateFields).forEach(key => {
    const field = templateFields[key];
    const editor = get(field);
    enableWheelScroll(editor, 36);
    editor.addEventListener('input', dismissSavedNotice);
    get('clear-' + field).addEventListener('click', () => {
        dismissSavedNotice();
        editor.value = '';
        editor.focus();
    });
    get('reset-' + field).addEventListener('click', () => {
        dismissSavedNotice();
        editor.value = templateDefaults[key];
    });
});
get('save-settings').addEventListener('click', savePreferences);
get('about-close').addEventListener('click', cancel);
get('about-done').addEventListener('click', cancel);
document.querySelectorAll('[data-support-link]').forEach(button => {
    button.addEventListener('click', () => {
        if (loaded) command('onSupportLink', {target: button.getAttribute('data-support-link')});
    });
});
get('account').addEventListener('click', () => { if (loaded) command('onLogin'); });
get('login-start').addEventListener('click', () => {
    if (loaded) command('onLogin', {remember: remember ? 'yes' : 'no'});
});
get('login-logout').addEventListener('click', () => { if (loaded) command('onLogout'); });
get('remember').addEventListener('click', toggleRemember);
document.addEventListener('keydown', event => {
    const key = String(event.key || '').toLowerCase();
    if ((event.ctrlKey || event.metaKey) && (key === 'a' || event.keyCode === 65) &&
        typeof event.target.select === 'function') {
        event.preventDefault();
        event.stopPropagation();
        event.target.select();
    } else if (key === 'escape' || event.keyCode === 27) {
        event.preventDefault();
        if (panel.id === 'login-panel' && get('language-button').getAttribute('aria-expanded') === 'true') {
            toggleLanguageList(false);
            get('language-button').focus();
        } else {
            cancel();
        }
    }
});

engine.whenReady.then(() => {
    engine.on('viewEnv.onDataChanged', () => {
        initialDraft();
        updateHistory();
        updateSettings();
    });
    engine.on('self.onScaleUpdated', () => {
        endWindowDrag();
        if (loaded) requestAnimationFrame(sizeWindow);
    });
    viewEnv.addDataChangedCallback('model', 0, true);
    initialDraft();
});
