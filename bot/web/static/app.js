{
  const tg = window.Telegram?.WebApp;
  const inTelegram = Boolean(tg?.initData);
  const root = document.getElementById("app");
  const TELLS = "sotuvchi aytadi";
  const PICKUP = { pickup: "Olib ketaman", delivery: "Yetkazib bering" };
  let shop = null;
  let section = "bike";
  let height = load("height");
  let panel = null; // sotuvchining boshqaruv sahifasi
  let screen = null; // orqaga qaytganda qaysi ekran ochilishi

  function load(key) {
    try { return localStorage.getItem(key) || ""; } catch { return ""; }
  }
  function store(key, value) {
    try { localStorage.setItem(key, value); } catch { /* saqlash o'chirilgan */ }
  }

  // Matn har doim textContent orqali qo'yiladi: sotuvchi yozgan belgi HTML bo'lib ketmaydi.
  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else if (key in node && key !== "list") node[key] = value;
      else node.setAttribute(key, value);
    }
    node.append(...children.filter((child) => child !== null && child !== undefined && child !== false));
    return node;
  }
  function icon(path, size = 22) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    for (const [k, v] of Object.entries({ viewBox: "0 0 22 22", width: size, height: size, "aria-hidden": "true" })) svg.setAttribute(k, v);
    const shape = document.createElementNS(ns, "path");
    const look = path.endsWith("Z") ? { fill: "currentColor" }
      : { fill: "none", stroke: "currentColor", "stroke-width": 2.6, "stroke-linecap": "round", "stroke-linejoin": "round" };
    for (const [k, v] of Object.entries({ d: path, ...look })) shape.setAttribute(k, v);
    svg.append(shape);
    return svg;
  }

  const price = (p) => p.price === null ? "Narxini " + TELLS : String(p.price).replace(/\B(?=(\d{3})+$)/g, " ") + " so'm";
  const picture = (p) => {
    const box = el("div", { className: "pic" }, el("b", {}, p.name.slice(0, 1).toUpperCase()));
    if (p.thumb) box.append(el("img", { src: p.thumb, alt: "", loading: "lazy", onerror: (e) => e.target.remove() }));
    return box;
  };

  function fitOf(p) {
    const own = Number(height);
    if (p.section !== "bike" || !(own >= 120 && own <= 220)) return null;
    if (!p.height) return { rank: 1, text: "Bo'yga mosligini so'rang" };
    return own >= p.height[0] && own <= p.height[1] ? { rank: 0, text: "Sizga mos" } : { rank: 2, text: "Bo'yingizga mos emas" };
  }
  function tags(p) {
    const fit = fitOf(p);
    return [
      fit && el("span", { className: fit.rank === 0 ? "tag yes" : "tag" }, fit.text),
      !p.in_stock && el("span", { className: "tag" }, "Oldindan buyurtma"),
    ].filter(Boolean).flatMap((tag) => [tag, " "]);
  }

  async function send(path, body) {
    const headers = { "X-Init-Data": tg?.initData || "" };
    let response;
    try {
      response = await fetch(path, body ? { method: "POST", body: JSON.stringify(body),
        headers: { ...headers, "Content-Type": "application/json" } } : { headers });
    } catch {
      throw new Error("Internet aloqasi yo'q. Qayta urinib ko'ring.");
    }
    if (response.ok) return response;
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || "Xatolik yuz berdi. Birozdan keyin qayta urinib ko'ring.");
  }
  const api = async (path, body) => (await send(path, body)).json();
  const apiFile = async (path) => (await send(path)).blob();

  function show(back, ...nodes) {
    root.querySelectorAll("video").forEach((video) => video.pause());
    document.querySelector("dialog")?.remove(); // Telegramning orqaga tugmasi ochiq oynani ham yopadi
    screen = back;
    if (inTelegram) back ? tg.BackButton.show() : tg.BackButton.hide();
    root.replaceChildren(...nodes.filter(Boolean));
    scrollTo(0, 0);
  }
  const goBack = () => screen && screen();
  const backButton = () => inTelegram ? null
    : el("button", { type: "button", className: "back", ariaLabel: "Orqaga", onclick: goBack }, icon("M13 4 L6 11 L13 18"));
  const footer = (...buttons) => el("div", { className: "foot" }, el("div", {}, ...buttons));

  // --- bosh sahifa ---
  let homeScroll = 0;
  function openFromHome(p) {
    homeScroll = scrollY;
    product(p);
  }
  function home() {
    const list = el("div", { className: "list" });
    const drawList = () => {
      const found = shop.products.filter((p) => p.section === section)
        .map((p) => ({ p, rank: fitOf(p)?.rank ?? 0 })).sort((a, b) => a.rank - b.rank);
      list.replaceChildren(...found.map(({ p }) =>
        el("button", { type: "button", className: "row", onclick: () => openFromHome(p) }, picture(p),
          el("div", {}, el("strong", {}, p.name),
            el("small", {}, [p.type, p.size].filter(Boolean).join(", ")),
            el("span", { className: "price" }, price(p)), el("br"), ...tags(p)))));
      if (!found.length) list.append(el("p", { className: "empty" }, "Bu bo'limda hozir mahsulot yo'q. Kerakli narsani sotuvchidan so'rang."));
    };
    const fit = el("label", { className: "fit" }, "Bo'yingiz, sm",
      el("input", { id: "height", type: "number", inputMode: "numeric", min: 120, max: 220, placeholder: "172", value: height,
        oninput: (e) => { height = e.target.value; store("height", height); drawList(); } }));
    const tabs = el("div", { className: "tabs" }, ...Object.entries(shop.sections).map(([key, label]) =>
      el("button", { type: "button", ariaPressed: String(key === section), onclick: (e) => {
        section = key;
        tabs.querySelectorAll("button").forEach((b) => { b.ariaPressed = String(b === e.currentTarget); });
        fit.hidden = section !== "bike";
        drawList();
      } }, label)));
    fit.hidden = section !== "bike";
    const withVideo = shop.products.filter((p) => p.video);
    show(null,
      el("header", { className: "head" },
        el("div", { className: "bar" }, el("img", { src: "static/logo.jpg", alt: "AKA MANA VELIK" }),
          el("button", { type: "button", className: "ghost", onclick: () => panel ? openPanel() : ask(null, home) },
            panel ? "Boshqaruv" : "Savol berish")),
        withVideo.length > 0 && el("div", { className: "circles" }, ...withVideo.map((p) =>
          el("button", { type: "button", className: "circle", onclick: () => openFromHome(p) }, picture(p), el("span", {}, p.name))))),
      tabs, fit, list,
      el("section", { className: "terms" }, el("h2", {}, "Yetkazish, kafolat va to'lov"),
        el("dl", {}, ...shop.terms.flatMap((t) => [el("dt", {}, t.label), el("dd", {}, t.text)]))));
    drawList();
    scrollTo(0, homeScroll);
  }

  // --- mahsulot ---
  function player(p) {
    const box = picture(p);
    const disc = el("div", { className: "disc" }, box);
    if (!p.video) return disc;
    const ns = "http://www.w3.org/2000/svg";
    const ring = document.createElementNS(ns, "svg");
    ring.setAttribute("viewBox", "0 0 100 100");
    const circles = [["#000", 3.4], ["#fff", 1.8]].map(([color, width]) => {
      const c = document.createElementNS(ns, "circle");
      for (const [k, v] of Object.entries({ cx: 50, cy: 50, r: 48.2, fill: "none", stroke: color, "stroke-width": width, pathLength: 100 })) c.setAttribute(k, v);
      ring.append(c);
      return c;
    });
    circles[1].setAttribute("stroke-dasharray", "0 100");
    const video = el("video", { src: `media/video/${p.id}#t=0.1`, playsInline: true, loop: true, preload: p.thumb ? "none" : "metadata" });
    video.setAttribute("playsinline", "");
    video.addEventListener("timeupdate", () => {
      if (video.duration) circles[1].setAttribute("stroke-dasharray", `${video.currentTime / video.duration * 100} 100`);
    });
    const play = el("button", { type: "button", className: "play", ariaLabel: "Videoni qo'yish yoki to'xtatish",
      onclick: () => { video.hidden = false; video.paused ? video.play().catch(() => {}) : video.pause(); } }, el("span", {}, icon("M7 4 L18 11 L7 18 Z", 26)));
    video.addEventListener("play", () => play.classList.add("playing"));
    video.addEventListener("pause", () => play.classList.remove("playing"));
    video.hidden = Boolean(p.thumb); // rasm bo'lsa, video bosilguncha yuklanmaydi
    video.addEventListener("error", () => { video.remove(); play.remove(); });
    box.append(video);
    disc.append(ring, play);
    return disc;
  }
  const seen = new Set();
  function product(p) {
    if (inTelegram && !panel && !seen.has(p.id)) {
      seen.add(p.id);
      api("api/view", { product: p.id }).catch(() => {}); // hisobot xaridorga xalaqit bermasin
    }
    const own = p.section === "bike" && !p.height && !fitOf(p) ? "Mos bo'yini " + TELLS : null;
    const specs = [
      ["Turi", p.type || TELLS], ["O'lchami", p.size], ["Mos bo'y", p.height && `${p.height[0]}-${p.height[1]} sm`],
      ["Rangi", p.color], p.section === "bike" && ["Tormozi", { yes: "Bor", no: "Yo'q" }[p.brake] || "Noma'lum"],
      p.section === "part" && ["Mosligi", p.fits, true], ["Izoh", p.note, true],
    ].filter((spec) => spec && spec[1]);
    const warnings = [
      p.section === "bike" && p.brake === "no" && "Bu velosipedda tormoz yo'q.",
      p.section === "bike" && !p.brake && "Tormozi bor-yo'qligi noma'lum, sotuvchidan so'rang.",
      p.section === "part" && !p.fits && "Qaysi velosipedga mosligi noma'lum, sotuvchidan so'rang.",
      !p.in_stock && "Hozir qolmagan, oldindan buyurtma berish mumkin.", own,
    ].filter(Boolean);
    show(home,
      el("div", { className: "stage" }, backButton(), player(p)),
      el("div", { className: "body" }, el("h1", {}, p.name), el("p", { className: "price" }, price(p)), ...tags(p),
        ...warnings.map((text) => el("p", { className: "warn" }, text)),
        el("dl", { className: "specs" }, ...specs.map(([label, value, wide]) =>
          el("div", { className: wide ? "wide" : "" }, el("dt", {}, label), el("dd", {}, value)))),
        !p.video && p.video_url && el("button", { type: "button", className: "link", onclick: () => openLink(p.video_url) }, "Videoni kanalda ko'rish")),
      footer(el("button", { type: "button", className: "main", onclick: () => order(p) }, p.in_stock ? "Buyurtma berish" : "Oldindan buyurtma"),
        el("button", { type: "button", className: "side", onclick: () => ask(p, () => product(p)) }, "Savol")));
  }
  function openLink(url) {
    if (inTelegram && url.startsWith("https://t.me/")) tg.openTelegramLink(url);
    else if (/^https?:\/\//.test(url)) window.open(url, "_blank", "noopener");
  }

  // --- buyurtma va savol ---
  function submitForm(fields, label, send) {
    const error = el("p", { className: "error", role: "alert", hidden: true });
    const button = el("button", { type: "submit", className: "main" }, label);
    return el("form", { noValidate: true, onsubmit: async (e) => {
      e.preventDefault();
      if (button.disabled) return;
      button.disabled = true;
      error.hidden = true;
      try {
        await send();
      } catch (problem) {
        error.textContent = problem.message;
        error.hidden = false;
        button.disabled = false;
        error.scrollIntoView({ block: "center" });
      }
    } }, ...fields, error, footer(button));
  }
  function done(title, text) {
    homeScroll = 0;
    show(home, el("div", { className: "done" }, el("h1", {}, title), el("p", {}, text)),
      footer(el("button", { type: "button", className: "main", onclick: home }, "Do'konga qaytish")));
  }
  function order(p) {
    let delivery = "pickup";
    const hints = { pickup: "Sotuvchi tasdiqlagach, manzil va lokatsiya Telegramga keladi.",
      delivery: "Yetkazish vaqtini kelishish uchun sotuvchi o'zi bog'lanadi." };
    const hint = el("p", { className: "hint" }, hints[delivery]);
    const ways = el("div", { className: "ways" }, ...Object.entries(PICKUP).map(([key, label]) =>
      el("button", { type: "button", ariaPressed: String(key === delivery), onclick: (e) => {
        delivery = key;
        ways.querySelectorAll("button").forEach((b) => { b.ariaPressed = String(b === e.currentTarget); });
        hint.textContent = hints[key];
      } }, label)));
    const name = el("input", { id: "name", type: "text", autocomplete: "given-name", maxLength: 60, value: load("name") || tg?.initDataUnsafe?.user?.first_name || "" });
    const phone = el("input", { id: "phone", type: "tel", autocomplete: "tel", maxLength: 25, placeholder: "+998 90 123 45 67", value: load("phone") });
    show(() => product(p),
      el("div", { className: "formhead" }, backButton(), el("h1", {}, p.name), el("p", {}, price(p))),
      submitForm([
        el("fieldset", {}, el("legend", {}, "Qanday olasiz?"), ways, hint),
        el("label", { className: "f" }, "Ismingiz", name),
        el("label", { className: "f" }, "Telefon raqamingiz", phone),
        el("p", { className: "hint" }, "Raqamingizni faqat sotuvchi ko'radi."),
      ], "Buyurtmani yuborish", async () => {
        const result = await api("api/order", { product: p.id, delivery, name: name.value, phone: phone.value,
          height: Number(height) || null });
        store("name", name.value.trim());
        store("phone", phone.value.trim());
        done(`Buyurtma #${result.id} qabul qilindi`, "Sotuvchi siz bilan bog'lanadi. Tasdiqlanganda botga xabar keladi.");
      }));
  }
  function ask(p, back) {
    homeScroll = p ? homeScroll : scrollY;
    const text = el("textarea", { id: "question", maxLength: 1000, placeholder: "Savolingizni yozing" });
    show(back,
      el("div", { className: "formhead" }, backButton(), el("h1", {}, "Sotuvchiga savol"), p && el("p", {}, p.name)),
      submitForm([el("label", { className: "f" }, "Savolingiz", text)], "Savolni yuborish", async () => {
        await api("api/question", { product: p?.id ?? null, text: text.value });
        done("Savolingiz ketdi", "Sotuvchining javobi botga, shaxsiy xabar bo'lib keladi.");
      }));
  }

  async function start() {
    try {
      shop = await api("api/catalog");
    } catch (problem) {
      failed(problem, start);
      return;
    }
    if (shop.owner) {
      panel = sellerPanel({ el, api, apiFile, show, backButton, footer, submitForm, picture, price, openLink,
        openShop, sections: shop.sections });
    }
    const wanted = Number(new URLSearchParams(location.search).get("p"));
    const found = shop.products.find((p) => p.id === wanted);
    if (found) product(found);
    else if (panel) await openPanel();
    else home();
  }
  async function openPanel() {
    try {
      await panel.open();
    } catch (problem) {
      failed(problem, openPanel);
    }
  }
  async function openShop() { // sotuvchi o'zgartirgan narx va qoldiq darrov ko'rinsin
    try {
      shop = await api("api/catalog");
    } catch { /* oldingi katalog ko'rsatiladi */ }
    homeScroll = 0;
    home();
  }
  function failed(problem, retry) {
    show(null, el("div", { className: "done" }, el("h1", {}, "Do'kon ochilmadi"), el("p", {}, problem.message)),
      footer(el("button", { type: "button", className: "main", onclick: retry }, "Qayta urinish")));
  }

  if (inTelegram) {
    tg.ready();
    tg.expand();
    if (tg.isVersionAtLeast("6.1")) {
      tg.setHeaderColor("#c3211e");
      tg.setBackgroundColor("#ffffff");
    }
    tg.BackButton.onClick(goBack);
  }
  start();
}
