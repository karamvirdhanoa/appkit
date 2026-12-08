// The phone draft (PhoneDraft, contract C6): the only code that stores anything
// on the phone, and only two items. ITEM, in local storage, is the one unsaved
// draft, tied to the signed-in account and kept from the first change while you
// type. TAB_ITEM, in this tab's session storage, holds only this tab's random
// token, the id of the draft this tab owns and the one-time Continue mark.
// The draft is wiped on a confirmed save, a confirmed Discard (D2, D3), sign-out
// (D4), the pages' wipe signals, another account signing in, or 30 days without
// a change (shared phone, US3.4). A stored draft
// is untrusted: it is read strictly, and its text only ever goes into form
// fields as values (security-design.md). Rules BR16.1 to BR16.15.
//
// Thought Record (BR19.18, contract C6 as changed): a third kind, "thought-record",
// kept while you type on S5 under the same one key. It holds only the entry's
// number and logged time (for the Start card), the save key, the count the page
// opened with, the five boxes, the belief, "Moods now" with any moods marked new,
// and which side-by-side choices are still to make; never columns 1 and 2. It is
// wiped by the page after a save (its key), a Clear or an entry delete (the
// entry's number), and like every draft by Discard and sign-out; a failed or
// refused save keeps it. A draft whose count no longer matches the entry's is
// out of date: continuing it shows the saved text beside it (BR19.21).
(function () {
  "use strict";
  var ITEM = "__APPKIT_PHONE_KEY_PREFIX__-unsaved-entry";
  var TAB_ITEM = "__APPKIT_PHONE_KEY_PREFIX__-tab";
  var LIMIT_MS = 15000;
  var KEEP_MS = 1000;
  var OLD_MS = 30 * 24 * 60 * 60 * 1000;
  var NOT_SAVED = "Not saved yet. Your text is kept on this phone. Try again.";
  var SIGNED_OUT = "Not saved yet. Sign in again, then try again. Your text is kept on this phone.";
  var DELETED = "This entry was deleted";
  var DELETED_EDIT = "This entry was deleted. Your unsaved edit is still on this phone.";
  var OLD_NOTE = "This unsaved entry is over 30 days old. Check My entries before saving, in case it was saved.";
  var KEPT = "Draft kept on this phone";
  var REFUSED = "Can't keep a draft on this phone. Save soon so nothing is lost.";
  var OTHER_TAB = "This unsaved entry was saved or discarded in another tab.";
  var FIELDS = ["when", "where", "situation", "notes"];
  // The form's own limits (web/forms.py); "when" holds the local time and its offset.
  var TEXT_LIMITS = { when: 40, where: 200, situation: 5000, notes: 5000 };
  var MOODS_MAX = 30;
  // Presets are short; own moods (My Moods) are expected to stay well inside this.
  var MOOD_NAME_MAX = 100;
  var DRAFT_PARTS = ["account", "kind", "entry", "key", "keptAt", "fields", "moods", "hot",
    "id", "startedAt", "failed", "ownerTab"];
  // "added" marks a mood added with "Add my own", created only when the entry is
  // saved (My Moods, BR17.5); it is true or left out.
  var MOOD_PARTS = ["name", "rating", "added"];
  var TAB_PARTS = ["tab", "draft", "cont"];
  var TR_KIND = "thought-record";
  var TR_BOXES = ["automatic_thoughts", "hot_thought", "evidence_for", "evidence_against", "balanced_thought"];
  var TR_COMPARED = TR_BOXES.concat(["belief", "rerate"]);
  var TR_PARTS = ["account", "kind", "entry", "key", "keptAt", "id", "startedAt", "failed", "ownerTab",
    "entryWhen", "version", "boxes", "belief", "rerate", "undecided"];
  var TR_TEXT_MAX = 5000;
  var VERSION_MAX = 999999999;
  var ENTRY_WHEN_SHAPE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/;
  var ACCOUNT_SHAPE = /^[0-9A-Za-z-]{1,64}$/;
  var ENTRY_SHAPE = /^\d{1,18}$/;
  var KEY_SHAPE = /^[A-Za-z0-9_-]{43}$/;
  var ID_SHAPE = /^[A-Za-z0-9_-]{22}$/;
  var WHEN_SHAPE = /^(?:(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,3})?)?)([+-]\d{2}:\d{2})?)?$/;
  var OFFSET_SHAPE = /^[+-]\d{2}:\d{2}$/;
  var RATING_TEXT = /^\d{1,3}$/;
  var EDIT_ADDRESS = /^\/entries\/(\d{1,18})\/edit$/;
  // The time script's format (local-time.js), like "Tue 21 Oct, 14:32".
  var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var body = document.body;
  var account = body.dataset.account || "";
  var token = randomId();
  var state = {
    owned: "", blocked: false, stopped: false, timer: null, lastWrite: 0,
    status: "", statusLink: false, keptOffset: "", opener: null,
    afterDiscard: null, signOutForm: null
  };

  // Small helpers ---------------------------------------------------------------

  function randomId() {
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return window.btoa(String.fromCharCode.apply(null, bytes))
      .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function pad(n) { return String(n).padStart(2, "0"); }
  function fold(text) { return String(text).toLocaleLowerCase(); }
  function nowText() { return new Date().toISOString(); }
  function isOlderThan(moment) { return Date.now() - Date.parse(moment) > OLD_MS; }
  // Counts characters as the laptop's form does, so an emoji counts once.
  function isText(value, max) {
    if (typeof value !== "string") { return false; }
    return value.length <= max || Array.from(value).length <= max;
  }
  function isMoment(value) { return isText(value, 40) && !Number.isNaN(Date.parse(value)); }
  function onlyParts(value, allowed) {
    if (!value || typeof value !== "object" || Array.isArray(value)) { return false; }
    return Object.keys(value).every(function (name) { return allowed.indexOf(name) !== -1; });
  }
  function parseObject(text) {
    try { return JSON.parse(text); } catch (e) { return null; }
  }
  function form() { return document.querySelector('[data-testid="entry-form"]'); }
  function trForm() { return document.querySelector('[data-testid="thought-record-form"]'); }
  // The form this page keeps a draft for: the entry form or S5's.
  function anyForm() { return form() || trForm(); }
  function isTr(f) { return !!f && f.dataset.formKind === TR_KIND; }
  function part(id) { return document.querySelector('[data-testid="' + id + '"]'); }
  function field(name) { return form().querySelector('[name="' + name + '"]'); }
  function trField(name) { return trForm().elements[name]; }

  // The two stored items. A refused write returns false; nothing else is stored. --

  function readText() {
    try { return window.localStorage.getItem(ITEM); } catch (e) { return null; }
  }
  function writeText(text) {
    try { window.localStorage.setItem(ITEM, text); return true; } catch (e) { return false; }
  }
  function wipeDraft() {
    try { window.localStorage.removeItem(ITEM); } catch (e) { /* storage is off: nothing is kept */ }
  }
  function readTab() {
    var text = null;
    try { text = window.sessionStorage.getItem(TAB_ITEM); } catch (e) { return null; }
    var item = text === null ? null : checkTab(parseObject(text));
    if (text !== null && !item) { wipeTab(); }
    return item;
  }
  function writeTab(draftId, cont) {
    var item = JSON.stringify({ tab: token, draft: draftId || "", cont: !!cont });
    try { window.sessionStorage.setItem(TAB_ITEM, item); } catch (e) { /* no shortcut: D3 asks instead */ }
  }
  function wipeTab() {
    try { window.sessionStorage.removeItem(TAB_ITEM); } catch (e) { /* storage is off: nothing is kept */ }
  }
  function checkTab(item) {
    if (!onlyParts(item, TAB_PARTS) || !ID_SHAPE.test(item.tab) || typeof item.cont !== "boolean") {
      return null;
    }
    return typeof item.draft === "string" && (item.draft === "" || ID_SHAPE.test(item.draft)) ? item : null;
  }

  // Reading a draft strictly (NFR5.8). Anything unexpected wipes it, unseen. -----

  function checkFields(fields) {
    if (!onlyParts(fields, FIELDS)) { return null; }
    var checked = {};
    var ok = FIELDS.every(function (name) {
      var value = fields[name] === undefined ? "" : fields[name];
      checked[name] = value;
      return isText(value, TEXT_LIMITS[name]);
    });
    return ok && WHEN_SHAPE.test(checked.when) ? checked : null;
  }
  // Ratings come as whole numbers, or as text holding one ("50") in the Mood log's copies.
  function checkRating(rating) {
    var number = typeof rating === "string" && RATING_TEXT.test(rating) ? Number(rating) : rating;
    var ok = typeof number === "number" && Number.isInteger(number) && number >= 0 &&
      number <= 100 && number % 5 === 0;
    return ok ? number : null;
  }
  function checkMoods(moods) {
    if (!Array.isArray(moods) || moods.length > MOODS_MAX) { return null; }
    var checked = [];
    var ok = moods.every(function (mood) {
      if (!onlyParts(mood, MOOD_PARTS) || !isText(mood.name, MOOD_NAME_MAX) || !mood.name) { return false; }
      if (mood.added !== undefined && mood.added !== true) { return false; }
      var rating = checkRating(mood.rating);
      var one = { name: mood.name, rating: rating };
      if (mood.added === true) { one.added = true; }
      checked.push(one);
      return rating !== null;
    });
    return ok ? checked : null;
  }
  function checkHot(hot, moods) {
    if (hot === "") { return true; }
    return typeof hot === "string" && moods.some(function (mood) { return fold(mood.name) === fold(hot); });
  }
  function checkBasics(d) {
    return onlyParts(d, DRAFT_PARTS) && isText(d.account, 64) && ACCOUNT_SHAPE.test(d.account) &&
      (d.kind === "new" ? d.entry === "" : d.kind === "edit" && isText(d.entry, 18) && ENTRY_SHAPE.test(d.entry)) &&
      isText(d.key, 43) && KEY_SHAPE.test(d.key) && isMoment(d.keptAt);
  }
  // The new parts are optional when read. Without an id it is the Mood log's older
  // copy, kept only after pressing Save: it gets a new id, starts when it was kept,
  // is marked "last save failed", and has no owning tab (security-design.md).
  function checkNewParts(d, draft) {
    if (d.id === undefined) {
      draft.id = randomId(); draft.startedAt = d.keptAt; draft.failed = true; draft.ownerTab = "";
      draft.older = true;
      return d.startedAt === undefined && d.failed === undefined && d.ownerTab === undefined;
    }
    draft.id = d.id;
    draft.startedAt = d.startedAt === undefined ? d.keptAt : d.startedAt;
    draft.failed = d.failed === undefined ? false : d.failed;
    draft.ownerTab = d.ownerTab === undefined ? "" : d.ownerTab;
    return isText(d.id, 22) && ID_SHAPE.test(d.id) && isMoment(draft.startedAt) &&
      typeof draft.failed === "boolean" && (draft.ownerTab === "" || (isText(draft.ownerTab, 22) && ID_SHAPE.test(draft.ownerTab)));
  }
  // The "thought-record" kind, read just as strictly (BR19.18) ----------------------

  function checkTenRating(rating) {
    var ok = typeof rating === "number" && Number.isInteger(rating) && rating >= 0 && rating <= 100 &&
      rating % 10 === 0;
    return ok ? rating : null;
  }
  function checkRerate(list) {
    if (!Array.isArray(list) || list.length > MOODS_MAX) { return null; }
    var checked = [];
    var ok = list.every(function (mood) {
      if (!onlyParts(mood, MOOD_PARTS) || !isText(mood.name, MOOD_NAME_MAX) || !mood.name) { return false; }
      if (mood.added !== undefined && mood.added !== true) { return false; }
      var one = { name: mood.name, rating: checkTenRating(mood.rating) };
      if (mood.added === true) { one.added = true; }
      checked.push(one);
      return one.rating !== null;
    });
    return ok ? checked : null;
  }
  function checkBoxes(boxes) {
    if (!onlyParts(boxes, TR_BOXES)) { return null; }
    var checked = {};
    var ok = TR_BOXES.every(function (name) {
      checked[name] = boxes[name] === undefined ? "" : boxes[name];
      return isText(checked[name], TR_TEXT_MAX);
    });
    return ok ? checked : null;
  }
  function checkUndecided(names) {
    if (names === undefined) { return []; }
    var ok = Array.isArray(names) && names.length <= TR_COMPARED.length && names.every(function (name, i) {
      return TR_COMPARED.indexOf(name) !== -1 && names.indexOf(name) === i;
    });
    return ok ? names.slice() : null;
  }
  function checkTrDraft(d) {
    var basics = onlyParts(d, TR_PARTS) && isText(d.account, 64) && ACCOUNT_SHAPE.test(d.account) &&
      isText(d.entry, 18) && ENTRY_SHAPE.test(d.entry) && isText(d.key, 43) && KEY_SHAPE.test(d.key) &&
      isMoment(d.keptAt) && isText(d.id, 22) && ID_SHAPE.test(d.id) && isMoment(d.startedAt) &&
      typeof d.failed === "boolean" && (d.ownerTab === "" || (isText(d.ownerTab, 22) && ID_SHAPE.test(d.ownerTab))) &&
      isText(d.entryWhen, 16) && ENTRY_WHEN_SHAPE.test(d.entryWhen) && Number.isInteger(d.version) &&
      d.version >= 0 && d.version <= VERSION_MAX && (d.belief === null || checkTenRating(d.belief) !== null);
    if (!basics) { return null; }
    var boxes = checkBoxes(d.boxes);
    var rerate = checkRerate(d.rerate);
    var undecided = checkUndecided(d.undecided);
    if (!boxes || !rerate || !undecided) { return null; }
    return {
      account: d.account, kind: TR_KIND, entry: d.entry, key: d.key, keptAt: d.keptAt, id: d.id,
      startedAt: d.startedAt, failed: d.failed, ownerTab: d.ownerTab, entryWhen: d.entryWhen,
      version: d.version, boxes: boxes, belief: d.belief, rerate: rerate, undecided: undecided
    };
  }

  function checkDraft(text) {
    var d = parseObject(text);
    if (d && typeof d === "object" && d.kind === TR_KIND) { return checkTrDraft(d); }
    if (!checkBasics(d)) { return null; }
    var fields = checkFields(d.fields);
    var moods = checkMoods(d.moods);
    if (!fields || !moods || !checkHot(d.hot, moods)) { return null; }
    var draft = { account: d.account, kind: d.kind, entry: d.entry, key: d.key, keptAt: d.keptAt,
      fields: fields, moods: moods, hot: d.hot };
    return checkNewParts(d, draft) ? draft : null;
  }
  function readDraft() {
    var text = readText();
    if (text === null) { return null; }
    var draft = checkDraft(text);
    if (!draft) { wipeDraft(); return null; }
    if (draft.older) {
      delete draft.older;
      writeText(JSON.stringify(draft));
    }
    return draft;
  }

  // Wipe signals and another account (BR16.3, BR16.9), before anything shows. ---
  // A draft unchanged for more than 30 days is deleted unseen too, checked before
  // the "keep it hidden on a page with no account" case (shared phone, owner's
  // choice Q1 C). Nothing is sent anywhere to decide any of this.

  var kept = readDraft();
  if (body.dataset.wipe === "all") { wipeTab(); }
  if (kept && (body.dataset.wipe === "all" || isOlderThan(kept.keptAt) ||
      (body.dataset.wipeKey && kept.key === body.dataset.wipeKey) ||
      (body.dataset.wipeThoughtRecord && kept.kind === TR_KIND && kept.entry === body.dataset.wipeThoughtRecord) ||
      (account && kept.account !== account))) {
    wipeDraft();
    wipeTab();
    kept = null;
  }

  // Messages, always fixed text set as plain text -------------------------------

  function setStatus(text, withLink) {
    state.status = text;
    state.statusLink = !!withLink;
    var line = part("draft-status");
    if (!line) { return; }
    line.querySelector('[data-role="draft-status-text"]').textContent = text;
    var link = part("draft-other-tab-link");
    if (link) { link.hidden = !withLink; }
  }
  function showDiscard(on) {
    var button = part("entry-form-discard-button") || part("tr-discard-button");
    if (button) { button.hidden = !on; }
  }
  function show(text, offerSave) {
    part("entry-form-status").textContent = "";
    var box = part("entry-form-not-saved");
    part("entry-form-not-saved-message").textContent = text;
    box.hidden = !text;
    var save = part("entry-form-save-button");
    save.disabled = false;
    save.textContent = "Save";
    save.hidden = !offerSave;
  }
  // After the returned form replaces the page's, put back what this tab knows.
  function refreshForm() {
    setStatus(state.status, state.statusLink);
    showDiscard(!!state.owned && !state.stopped);
    if (state.keptOffset) { field("when_offset").value = state.keptOffset; }
  }

  // Taking and keeping the draft (BR16.2, BR16.12, BR16.14) ----------------------

  function whenWithOffset() {
    var local = field("when").value;
    var offset = field("when_offset").value;
    return local ? local + (OFFSET_SHAPE.test(offset) ? offset : "") : "";
  }
  // S5's draft: only BR19.18's fields, from a fixed list. An item still waiting
  // for its side-by-side choice keeps this phone's text, not the saved one.
  function trRows(f) {
    var rows = [];
    Array.prototype.forEach.call(f.querySelectorAll('[data-testid="tr-mood-row"]'), function (row) {
      var on = row.querySelector('[data-role="on"]');
      if (on.type === "checkbox" && !on.checked) { return; }
      var mood = {
        name: row.querySelector('[data-role="name"]').value,
        rating: Number(row.querySelector('[data-role="rating"]').value)
      };
      if (row.querySelector('[data-role="new"]')) { mood.added = true; }
      rows.push(mood);
    });
    return rows;
  }
  function mineRows(block) {
    return Array.prototype.map.call(block.querySelectorAll('[data-role="mine-name"]'), function (name, i) {
      var mood = { name: name.value, rating: Number(block.querySelectorAll('[data-role="mine-rating"]')[i].value) };
      if (block.querySelector('[name="' + name.name.replace(/-name$/, "-new") + '"]')) { mood.added = true; }
      return mood;
    });
  }
  function takeTrDraft(f, base) {
    var draft = {
      account: account, kind: TR_KIND, entry: f.dataset.entry, key: trField("save_key").value,
      keptAt: nowText(), id: base.id, startedAt: base.startedAt, failed: base.failed, ownerTab: token,
      entryWhen: f.dataset.entryWhen, version: Number(trField("version").value), boxes: {},
      belief: null, rerate: trRows(f), undecided: []
    };
    TR_BOXES.forEach(function (name) { draft.boxes[name] = trField(name).value; });
    if (draft.boxes.balanced_thought.trim()) { draft.belief = Number(trField("belief").value); }
    Array.prototype.forEach.call(f.querySelectorAll('[data-testid="tr-compare"]'), function (block) {
      var name = block.dataset.compare;
      draft.undecided.push(name);
      if (name === "rerate") {
        draft.rerate = mineRows(block);
      } else {
        var mine = block.querySelector('[data-role="mine-value"]').value;
        if (name === "belief") { draft.belief = mine === "" ? null : Number(mine); } else { draft.boxes[name] = mine; }
      }
    });
    return draft;
  }
  function takeDraft(f, base) {
    return isTr(f) ? takeTrDraft(f, base) : takeEntryDraft(f, base);
  }
  function takeEntryDraft(f, base) {
    var draft = {
      account: account, kind: f.dataset.formKind, entry: f.dataset.entry || "",
      key: field("save_key").value, keptAt: nowText(), fields: {}, moods: [],
      hot: field("hot_mood").value, id: base.id, startedAt: base.startedAt,
      failed: base.failed, ownerTab: token
    };
    FIELDS.forEach(function (name) { draft.fields[name] = field(name).value; });
    draft.fields.when = whenWithOffset();
    Array.prototype.forEach.call(f.querySelectorAll('[data-testid="chosen-mood"]'), function (row) {
      var mood = {
        name: row.querySelector('[data-role="name"]').value,
        rating: Number(row.querySelector('[data-role="rating"]').value)
      };
      if (row.querySelector('[data-role="new"]')) { mood.added = true; }
      draft.moods.push(mood);
    });
    return draft;
  }
  function freshBase() { return { id: randomId(), startedAt: nowText(), failed: false }; }
  function ownsStored(stored) {
    return !!stored && stored.id === state.owned && stored.ownerTab === token;
  }
  function put(draft) {
    state.lastWrite = Date.now();
    if (!writeText(JSON.stringify(draft))) {
      setStatus(REFUSED);
      return false;
    }
    if (state.owned !== draft.id) {
      state.owned = draft.id;
      writeTab(draft.id, false);
    }
    if (!state.status || state.status === REFUSED) { setStatus(KEPT); }
    showDiscard(true);
    return true;
  }
  function stop() {
    state.stopped = true;
    clearTimeout(state.timer);
    state.timer = null;
    setStatus(OTHER_TAB, true);
    showDiscard(false);
  }
  // Writes only while this tab owns the draft, or when there is none to overwrite.
  function keepNow() {
    clearTimeout(state.timer);
    state.timer = null;
    var f = anyForm();
    if (!f || state.stopped || state.blocked) { return; }
    var stored = readDraft();
    if (state.owned && !ownsStored(stored)) { stop(); return; }
    if (!state.owned && stored) { openClash(); return; }
    put(takeDraft(f, state.owned ? stored : freshBase()));
  }
  // The first change is kept at once; after that, at most once a second (NFR8.10).
  function noteChange() {
    if (state.stopped || state.blocked || state.timer) { return; }
    var wait = Math.max(0, KEEP_MS - (Date.now() - state.lastWrite));
    // Even "at once" waits for this change's own handlers, so the draft holds it.
    state.timer = setTimeout(keepNow, wait);
  }
  function keepPending() { if (state.timer) { keepNow(); } }
  function markFailed() {
    if (!state.owned || state.stopped) { return; }
    var stored = readDraft();
    if (!ownsStored(stored)) { stop(); return; }
    stored.failed = true;
    stored.keptAt = nowText();
    if (!writeText(JSON.stringify(stored))) { setStatus(REFUSED); }
  }

  // Saving (BR16.3, BR16.4, BR16.15), as the Mood log does -----------------------

  function refused(text, offerSave) {
    markFailed();
    show(text, offerSave);
  }
  // A refused save: the returned form goes in place, read by the page parser,
  // so nothing in it runs.
  function putForm(html) {
    markFailed();
    var returned = new DOMParser().parseFromString(html, "text/html").querySelector("main");
    var main = document.querySelector("main");
    if (!returned) { show(NOT_SAVED, true); return; }
    main.replaceChildren.apply(main, Array.prototype.map.call(returned.childNodes, function (node) {
      return document.importNode(node, true);
    }));
    document.dispatchEvent(new CustomEvent("journal:form-replaced"));
    refreshForm();
    var summary = part("entry-form-error-summary");
    if (summary) { summary.focus(); }
  }
  function saved(reply) {
    clearTimeout(state.timer);
    state.timer = null;
    state.stopped = true;
    wipeDraft();
    writeTab("", false);
    window.location.replace(reply.entry);
  }
  function handle(response, f) {
    var type = response.headers.get("Content-Type") || "";
    if (response.status === 422 && type.indexOf("text/html") === 0) {
      return response.text().then(putForm);
    }
    if (response.status === 404 && f.dataset.formKind === "edit") { refused(DELETED_EDIT, false); return null; }
    if (type.indexOf("application/json") !== 0) { refused(NOT_SAVED, true); return null; }
    return response.json().then(function (reply) {
      if (response.status === 200 && reply.result === "saved" && /^\/entries\/\d+$/.test(reply.entry)) {
        saved(reply);
      } else if (response.status === 200 && reply.result === "deleted") {
        refused(f.dataset.formKind === "edit" ? DELETED_EDIT : DELETED, false);
      } else if (response.status === 401 && reply.result === "signed-out") {
        refused(SIGNED_OUT, true);
      } else {
        refused(NOT_SAVED, true);
      }
    });
  }
  // The draft is brought up to date before the save is sent, if this tab may write it.
  function keepForSave(f) {
    clearTimeout(state.timer);
    state.timer = null;
    if (state.stopped || state.blocked) { return; }
    var stored = readDraft();
    if (state.owned ? ownsStored(stored) : !stored) {
      put(takeDraft(f, state.owned ? stored : freshBase()));
    } else if (state.owned) {
      stop();
    }
  }
  function send(f) {
    if (state.keptOffset) { field("when_offset").value = state.keptOffset; }
    keepForSave(f);
    var save = part("entry-form-save-button");
    save.disabled = true;
    save.textContent = "Saving...";
    part("entry-form-status").textContent = "Saving...";
    var giveUp = new AbortController();
    var timer = setTimeout(function () { giveUp.abort(); }, LIMIT_MS);
    fetch(f.action, {
      method: "POST", body: new FormData(f), headers: { "__APPKIT_SCRIPT_HEADER__": "1" },
      credentials: "same-origin", redirect: "manual", signal: giveUp.signal
    }).then(function (response) { return handle(response, f); })
      .catch(function () { refused(NOT_SAVED, true); })
      .then(function () { clearTimeout(timer); });
  }

  // Opening a form (BR16.7, BR16.11, W1) -----------------------------------------

  function formAddress(d) {
    if (d.kind === TR_KIND) { return "/entries/" + d.entry + "/thought-record"; }
    return d.kind === "edit" ? "/entries/" + d.entry + "/edit" : "/entries/new";
  }
  function isDraftsForm(d, f) {
    return d.kind === f.dataset.formKind && d.entry === (f.dataset.entry || "");
  }
  // A reload, or Back or Forward, as the browser reports it.
  function isReturn() {
    var entries = window.performance && window.performance.getEntriesByType ?
      window.performance.getEntriesByType("navigation") : [];
    var type = entries.length ? entries[0].type : "";
    return type === "reload" || type === "back_forward";
  }
  function splitWhen(when) {
    var match = WHEN_SHAPE.exec(when || "");
    return { local: match && match[1] ? match[1] : "", offset: match && match[2] ? match[2] : "" };
  }
  function restore(f, d) {
    var when = splitWhen(d.fields.when);
    FIELDS.forEach(function (name) { field(name).value = name === "when" ? when.local : d.fields[name]; });
    // A draft whose key was first used over 30 days ago keeps the page's fresh key:
    // the laptop may have forgotten its own (BR16.11). Measured from startedAt, the
    // first save attempt, as keptAt moves with every change. The fresh key starts
    // its age again, so a later restore keeps it and never swaps again.
    var old = isOlderThan(d.startedAt);
    if (old) { d.startedAt = nowText(); } else { field("save_key").value = d.key; }
    document.dispatchEvent(new CustomEvent("journal:set-moods", { detail: { moods: d.moods, hot: d.hot } }));
    document.dispatchEvent(new CustomEvent("journal:form-replaced"));
    // "When" keeps the offset it was typed with until it is changed (NFR11.4).
    state.keptOffset = when.offset;
    if (when.offset) { field("when_offset").value = when.offset; }
    // Claims the draft for this tab: its token replaces any other tab's.
    put(takeDraft(f, d));
    show(old ? OLD_NOTE : "", true);
    setStatus(d.failed ? NOT_SAVED : KEPT);
    document.dispatchEvent(new CustomEvent("journal:draft-restored"));
  }
  // S5: the draft's values go in through the S5 script, always as values. A draft
  // taken before the Thought Record changed elsewhere (its count no longer the
  // entry's) shows each differing item beside the saved one instead (BR19.21);
  // the laptop's own out-of-date reply already shows them. Either way the draft
  // then carries the entry's count now, so the next Save works as usual.
  function restoreTr(f, d) {
    // As restore: the key's age is from startedAt, and a fresh key restarts it.
    var old = isOlderThan(d.startedAt);
    if (old) { d.startedAt = nowText(); }
    if (f.dataset.outOfDate !== "1") {
      if (!old) { trField("save_key").value = d.key; }
      var values = { belief: d.belief, rerate: d.rerate };
      TR_BOXES.forEach(function (name) { values[name] = d.boxes[name]; });
      var detail = { values: values, compareAll: d.version !== Number(trField("version").value), undecided: d.undecided };
      document.dispatchEvent(new CustomEvent("journal:tr-set", { detail: detail }));
    }
    if (f.dataset.saveFailed === "1") { d.failed = true; }
    put(takeDraft(f, d));
    setStatus(d.failed ? NOT_SAVED : KEPT);
    document.dispatchEvent(new CustomEvent("journal:draft-restored"));
  }
  function openForm(f) {
    var tab = readTab();
    var cont = !!tab && tab.cont;
    if (cont) { writeTab(tab.draft, false); }
    if (!kept) { return; }
    var mine = !!tab && tab.draft === kept.id;
    var restoreHere = isDraftsForm(kept, f) &&
      (kept.kind === "edit" || kept.kind === TR_KIND || (mine && cont) || (mine && isReturn()));
    if (!restoreHere) { openClash(); } else if (isTr(f)) { restoreTr(f, kept); } else { restore(f, kept); }
  }

  // Dialogs D2, D3 and D4 (NFR6.2): modal, Escape is Cancel, focus goes back. ----

  function openDialog(id, opener) {
    var dialog = part(id);
    state.opener = opener || document.activeElement;
    if (!dialog.open) { dialog.showModal(); }
  }
  function closeDialog(id, focusOn) {
    var dialog = part(id);
    if (dialog && dialog.open) { dialog.close(); }
    var target = focusOn || state.opener;
    if (target && document.contains(target) && !target.hidden) { target.focus(); }
  }
  function focusHeading() {
    var heading = document.querySelector("h1");
    heading.setAttribute("tabindex", "-1");
    return heading;
  }
  function openClash() {
    clearTimeout(state.timer);
    state.timer = null;
    state.blocked = true;
    openDialog("draft-clash-dialog", focusHeading());
  }
  function clashContinue() {
    var d = readDraft();
    if (!d) { clashClose(); return; }
    writeTab(d.id, true);
    window.location.replace(formAddress(d));
  }
  function clashDiscard() {
    wipeDraft();
    writeTab("", false);
    clashClose();
  }
  function clashClose() {
    state.blocked = false;
    closeDialog("draft-clash-dialog", focusHeading());
  }
  // Back to where you came from, or Start.
  function clashCancel() {
    var cameFromApp = document.referrer.indexOf(window.location.origin + "/") === 0;
    if (cameFromApp && window.history.length > 1) { window.history.back(); } else { window.location.replace("/"); }
  }
  function askDiscard(after, opener) {
    state.afterDiscard = after;
    openDialog("discard-draft-dialog", opener);
  }
  function confirmDiscard() {
    clearTimeout(state.timer);
    state.timer = null;
    wipeDraft();
    writeTab("", false);
    state.owned = "";
    closeDialog("discard-draft-dialog", document.body);
    if (state.afterDiscard) { state.afterDiscard(); }
  }
  function confirmSignOut() {
    wipeDraft();
    wipeTab();
    closeDialog("sign-out-draft-dialog", document.body);
    // submit() sends the form without another submit event, so D4 isn't asked again.
    state.signOutForm.submit();
  }

  // The Start card (BR16.6) and the deleted entry (BR16.15) ----------------------

  function formatDay(moment) {
    return DAYS[moment.getDay()] + " " + moment.getDate() + " " + MONTHS[moment.getMonth()];
  }
  function formatMoment(moment) {
    return formatDay(moment) + ", " + pad(moment.getHours()) + ":" + pad(moment.getMinutes());
  }
  // The kind and times only, never the draft's text.
  function cardText(d) {
    if (d.kind === TR_KIND) {
      var entryDay = new Date(d.entryWhen);
      return "You have an unsaved Thought Record" +
        (Number.isNaN(entryDay.getTime()) ? "" : " for " + formatDay(entryDay));
    }
    var started = formatMoment(new Date(d.startedAt));
    if (d.kind === "new") { return "You have an unsaved entry started " + started; }
    var day = new Date(splitWhen(d.fields.when).local);
    var edited = Number.isNaN(day.getTime()) ? "" : " to " + formatDay(day);
    return "You have an unsaved edit" + edited + ", started " + started;
  }
  function showCard() {
    var card = part("draft-card");
    if (!card) { return; }
    var d = readDraft();
    card.hidden = !d;
    card.querySelector('[data-role="draft-card-text"]').textContent = d ? cardText(d) : "";
  }
  function cardContinue() {
    var d = readDraft();
    if (!d) { showCard(); return; }
    writeTab(d.id, true);
    window.location.assign(formAddress(d));
  }
  function cardDiscarded() {
    showCard();
    part("start-log-mood-link").focus();
  }
  function showDeleted() {
    var area = part("draft-deleted");
    var match = EDIT_ADDRESS.exec(window.location.pathname);
    if (!area || !kept || !match || kept.kind !== "edit" || kept.entry !== match[1]) { return; }
    var tab = readTab();
    if (tab && tab.cont) { writeTab(tab.draft, false); }
    area.hidden = false;
    setStatus(DELETED_EDIT);
  }
  function deletedDiscarded() {
    part("draft-deleted").hidden = true;
    setStatus("");
    part("entry-missing-back-link").focus();
  }

  // Sign out (BR16.8): D4 first when a draft is kept, then always wiped. --------

  function signOut(event, signOutForm) {
    if (!readDraft()) { wipeTab(); return; }
    event.preventDefault();
    state.signOutForm = signOutForm;
    openDialog("sign-out-draft-dialog", signOutForm.querySelector("button"));
  }

  // Events -----------------------------------------------------------------------

  var CLICKS = {
    "entry-form-discard-button": function (button) {
      askDiscard(function () { window.location.replace(part("entry-form-back-link").href); }, button);
    },
    "tr-discard-button": function (button) {
      askDiscard(function () { window.location.replace(part("tr-back-link").href); }, button);
    },
    "discard-draft-cancel-button": function () { closeDialog("discard-draft-dialog"); },
    "discard-draft-discard-button": confirmDiscard,
    "draft-clash-continue-button": clashContinue,
    "draft-clash-discard-button": clashDiscard,
    "draft-clash-cancel-button": clashCancel,
    "sign-out-draft-cancel-button": function () { closeDialog("sign-out-draft-dialog"); },
    "sign-out-draft-discard-button": confirmSignOut,
    "draft-card-continue-button": cardContinue,
    "draft-card-discard-button": function (button) { askDiscard(cardDiscarded, button); },
    "draft-deleted-discard-button": function (button) { askDiscard(deletedDiscarded, button); }
  };
  var ESCAPES = {
    "discard-draft-dialog": function () { closeDialog("discard-draft-dialog"); },
    "draft-clash-dialog": clashCancel,
    "sign-out-draft-dialog": function () { closeDialog("sign-out-draft-dialog"); }
  };
  var CHANGING_ROLES = ["remove", "examine", "undo", "add-own", "rerate", "use-mine", "keep-saved"];

  function isFormChange(target) {
    var f = anyForm();
    if (!f || !f.contains(target) || target.id === "mood-search") { return false; }
    if (target.tagName !== "BUTTON") { return true; }
    return target.classList.contains("mood-button") || CHANGING_ROLES.indexOf(target.dataset.role) !== -1;
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("button[data-testid]");
    var action = button && CLICKS[button.dataset.testid];
    if (action) { action(button); return; }
    var changed = event.target.closest("button");
    if (changed && isFormChange(changed)) { noteChange(); }
  });
  document.addEventListener("input", function (event) {
    if (!isFormChange(event.target)) { return; }
    if (event.target.name === "when") { state.keptOffset = ""; }
    noteChange();
  });
  document.addEventListener("change", function (event) {
    if (isFormChange(event.target)) { noteChange(); }
  });
  // A dialog's Escape is its Cancel. "cancel" doesn't bubble, so listen as it passes.
  document.addEventListener("cancel", function (event) {
    var action = event.target.dataset && ESCAPES[event.target.dataset.testid];
    if (!action) { return; }
    event.preventDefault();
    action();
  }, true);
  document.addEventListener("submit", function (event) {
    var target = event.target;
    if (target.matches("[data-sign-out-form]")) { signOut(event, target); return; }
    // S5 is sent as a plain form post; its draft is brought up to date first, and
    // the page that follows says whether to wipe it.
    if (target === trForm()) { keepForSave(target); return; }
    var f = form();
    if (target !== f || !account || !window.fetch) { return; }
    event.preventDefault();
    if (!part("entry-form-save-button").disabled && !state.blocked) { send(f); }
  });
  // Another tab saved, discarded or took the draft: this tab stops writing (NFR9.16).
  window.addEventListener("storage", function (event) {
    if (event.key !== ITEM && event.key !== null) { return; }
    if (state.owned && !state.stopped && !ownsStored(readDraft())) { stop(); }
    showCard();
  });
  // A pending write is made at once when the page is hidden or left (NFR9.14).
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") { keepPending(); }
  });
  window.addEventListener("pagehide", keepPending);
  // A page brought back from the browser's memory checks it still owns its draft.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted && state.owned && !state.stopped && !ownsStored(readDraft())) { stop(); }
    if (event.persisted) { showCard(); }
  });
  // After the form script has set itself up.
  document.addEventListener("DOMContentLoaded", function () {
    if (anyForm()) { openForm(anyForm()); }
    showCard();
    showDeleted();
  });
})();
