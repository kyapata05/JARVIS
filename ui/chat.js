const $ = selector => document.querySelector(selector);
const openedFromDisk = location.protocol === "file:";
const token = openedFromDisk ? "" : location.hash.slice(1) || sessionStorage.getItem("jarvisKey");
if (!openedFromDisk && location.hash) {
    sessionStorage.setItem("jarvisKey", token);
    history.replaceState(null, "", "/chat");
}

let session = token ? crypto.randomUUID() : "";
let voiceOn = token && sessionStorage.getItem("jarvisChatVoice") !== "off";
let pending = false;
let micPaused = false;
let changingMic = false;
let audioContext;
let currentAudio;
let audioRequest;
let images = [];
let lastAlert = null;

function status(text) {
    $("#status").textContent = text;
}

async function request(path, body, signal) {
    const response = await fetch(path, {
        method: body === undefined ? "GET" : "POST",
        headers: {Authorization: "Bearer " + token, "Content-Type": "application/json"},
        body: body === undefined ? undefined : JSON.stringify(body),
        signal,
    });
    if (response.status === 403) throw Error("Open Chat Console again from the JARVIS tray.");
    if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw Error(result.message || "JARVIS could not complete that request.");
    }
    return response;
}

async function refreshMic() {
    const data = await (await request("/status?alert_after=" + (lastAlert ?? 0))).json();
    micPaused = data.paused;
    $("#mic-label").textContent = micPaused ? "Mic paused" : "Mic on";
    $("#mic").dataset.active = String(!micPaused);
    $("#mic").setAttribute("aria-label", micPaused ? "Resume microphone" : "Pause microphone");
    $("#mic").disabled = changingMic;
    if (data.notifications) {
        if (lastAlert !== null) {
            for (const notice of data.notifications.items) {
                if (notice.id > lastAlert) addMessage("notice", notice.message);
            }
        }
        lastAlert = Math.max(lastAlert ?? 0, data.notifications.latest);
    }
}

$("#mic").addEventListener("click", async () => {
    if (changingMic) return;
    changingMic = true;
    $("#mic").disabled = true;
    try {
        await request(micPaused ? "/resume" : "/pause", {});
        await refreshMic();
        status(micPaused ? "Microphone paused. Typed commands still work." : "Wake-word listening resumed.");
    } catch (error) {
        status(error.message);
    } finally {
        changingMic = false;
        $("#mic").disabled = false;
    }
});

function reflectVoice() {
    $("#voice").textContent = voiceOn ? "Voice on" : "Voice off";
    $("#voice").setAttribute("aria-pressed", String(voiceOn));
}

async function prepareAudio() {
    audioContext ||= new AudioContext();
    await audioContext.resume();
}

function stopAudio() {
    audioRequest?.abort();
    audioRequest = null;
    if (currentAudio) {
        currentAudio.onended = null;
        currentAudio.stop();
        currentAudio.disconnect();
        currentAudio = null;
    }
    $("#stop-audio").hidden = true;
}

async function readAloud(ref, ready) {
    stopAudio();
    const controller = new AbortController();
    audioRequest = controller;
    $("#stop-audio").hidden = false;
    status("Preparing spoken reply…");
    try {
        await ready;
        const response = await request("/chat/resource?ref=" + encodeURIComponent(ref), undefined, controller.signal);
        const pcm = await audioContext.decodeAudioData(await response.arrayBuffer());
        if (controller.signal.aborted) return;
        const playback = audioContext.createBufferSource();
        playback.buffer = pcm;
        playback.connect(audioContext.destination);
        currentAudio = playback;
        playback.onended = () => {
            if (currentAudio !== playback) return;
            playback.disconnect();
            currentAudio = null;
            audioRequest = null;
            $("#stop-audio").hidden = true;
            status("Voice uses your Windows audio output.");
        };
        playback.start();
        status("Speaking through your Windows audio output.");
    } catch (error) {
        if (!controller.signal.aborted) {
            stopAudio();
            status(error.name === "NotAllowedError" ? "Select Read aloud to play this reply." : error.message);
        }
    }
}

$("#voice").addEventListener("click", () => {
    voiceOn = !voiceOn;
    sessionStorage.setItem("jarvisChatVoice", voiceOn ? "on" : "off");
    reflectVoice();
    if (voiceOn) {
        prepareAudio().catch(() => {});
        status("Voice uses your Windows audio output.");
    } else {
        stopAudio();
        status("Automatic voice playback is off.");
    }
});
$("#stop-audio").addEventListener("click", () => {
    stopAudio();
    status("Playback stopped.");
});

function element(tag, text, className) {
    const item = document.createElement(tag);
    item.textContent = text;
    if (className) item.className = className;
    return item;
}

function button(label, handler, className) {
    const item = element("button", label, className);
    item.type = "button";
    item.addEventListener("click", handler);
    return item;
}

function scrollToLatest() {
    const viewport = $("#viewport");
    viewport.scrollTop = viewport.scrollHeight;
}

function addMessage(role, text) {
    $("#welcome").hidden = true;
    const item = element("article", "", "message " + role);
    const content = element("p", text, "bubble");
    item.append(element("h2", {user: "You", notice: "Reminder"}[role] || "JARVIS"), content);
    $("#messages").append(item);
    scrollToLatest();
    return {item, content};
}

async function loadImage(card, region) {
    try {
        const response = await request("/chat/resource?ref=" + encodeURIComponent(card.ref));
        const data = await response.blob();
        if (!region.isConnected) return;
        const url = URL.createObjectURL(data);
        images.push(url);
        const image = document.createElement("img");
        image.alt = card.title;
        image.src = url;
        image.addEventListener("load", scrollToLatest, {once: true});
        region.append(image);
    } catch (error) {
        region.append(element("p", error.message));
    }
}

function renderCards(cards, destination) {
    if (!cards.length) return;
    const group = element("section", "", "cards");
    group.setAttribute("aria-label", "Results");
    destination.append(group);
    for (const card of cards) {
        const row = element("article", "", "card");
        row.append(element("h3", card.title));
        group.append(row);
        if (card.kind === "source") {
            let url;
            try { url = new URL(card.url); } catch {}
            if (url && ["http:", "https:"].includes(url.protocol) && !url.username && !url.password) {
                const link = element("a", "Open source");
                link.href = url.href;
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                row.append(link);
            }
            row.append(element("p", [card.source, card.date].filter(Boolean).join(" · ")));
            if (card.description) row.append(element("p", card.description));
        } else if (card.kind === "file") {
            if (!/[\r\n"]/.test(card.path)) {
                row.append(button("Open", () => send('open file "' + card.path + '"')));
            }
            row.append(element("p", card.path));
        } else if (card.kind === "image") {
            loadImage(card, row);
        }
    }
}

async function send(text) {
    if (pending || !text || !token) return;
    const audioReady = voiceOn ? prepareAudio().catch(error => error) : null;
    stopAudio();
    pending = true;
    $("#send").disabled = $("#new-chat").disabled = true;
    document.querySelectorAll(".choices button").forEach(item => { item.disabled = true; });
    addMessage("user", text);
    const reply = addMessage("assistant", "Working…");
    try {
        const data = await (await request("/chat/command", {session, text})).json();
        const count = data.cards.length;
        reply.content.textContent = data.cards[0]?.kind === "file"
            ? "Found " + count + (count === 1 ? " matching file." : " matching files.")
            : data.message;
        renderCards(data.cards, reply.item);
        const tools = element("div", "", "tools");
        reply.item.append(tools);
        if (data.confirm) {
            const choices = element("div", "", "choices");
            choices.append(button("Yes", () => send("yes")), button("No", () => send("no")));
            tools.append(choices);
        }
        if (data.speech) {
            tools.append(button("Read aloud", () => readAloud(data.speech, prepareAudio()), "link"));
            if (audioReady && voiceOn) {
                const audioError = await audioReady;
                if (audioError) status("Select Read aloud to play this reply.");
                else readAloud(data.speech);
            }
        }
    } catch (error) {
        reply.content.textContent = error.message;
    } finally {
        pending = false;
        $("#send").disabled = $("#new-chat").disabled = false;
        scrollToLatest();
        $("#prompt").focus();
    }
}

$("#composer").addEventListener("submit", event => {
    event.preventDefault();
    const prompt = $("#prompt");
    const text = prompt.value.trim();
    if (!text || pending || !token) return;
    prompt.value = "";
    send(text);
});
$("#prompt").addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        $("#composer").requestSubmit();
    }
});
document.querySelectorAll("[data-command]").forEach(item => item.addEventListener("click", () => send(item.dataset.command)));
$("#new-chat").addEventListener("click", () => {
    stopAudio();
    session = crypto.randomUUID();
    images.forEach(url => URL.revokeObjectURL(url));
    images = [];
    $("#messages").replaceChildren();
    $("#welcome").hidden = false;
    $("#prompt").value = "";
    $("#prompt").focus();
});
reflectVoice();
if (!token) {
    $(".toolbar").hidden = true;
    $(".dock").hidden = true;
    $("#welcome").hidden = true;
    $("#launch-help").hidden = false;
} else {
    refreshMic().catch(error => status(error.message));
    setInterval(() => refreshMic().catch(() => { $("#mic").disabled = true; }), 3000);
    $("#prompt").focus();
}
