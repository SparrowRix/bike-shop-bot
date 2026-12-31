// Sotuvchi sahifalari. Umumiy yordamchilar app.js dan keladi, huquqni har so'rovda server tekshiradi.
function sellerPanel({ el, api, apiFile, show, backButton, footer, submitForm, picture, price, openLink, openShop, sections }) {
  const TABS = { orders: "Buyurtma", products: "Mahsulot", stats: "Hisobot", terms: "Sozlama" };
  const NEEDS = { orders: ["orders"], products: ["products"], stats: ["stats"], terms: ["settings", "sellers"] };
  const can = (right) => state.rights.includes(right);
  let state = null;
  let tab = "orders";
  let scroll = 0;
  let atHome = false;
  const covers = new Map(); // tasdiqlanmagan video muqovalari

  // --- umumiy ---
  function toast(text) {
    document.querySelector(".toast")?.remove();
    const box = el("div", { className: "toast", role: "status" }, text);
    document.body.append(box);
    setTimeout(() => box.remove(), 5000);
  }
  function choose(title, text, options) {
    return new Promise((resolve) => {
      const pick = (value) => { dialog.close(); dialog.remove(); resolve(value); };
      const dialog = el("dialog", { className: "sheet", oncancel: () => pick(null) },
        el("h2", {}, title), text && el("p", {}, text),
        ...options.map(([value, label, look]) =>
          el("button", { type: "button", className: look || "side", onclick: () => pick(value) }, label)),
        el("button", { type: "button", className: "plain", onclick: () => pick(null) }, "Orqaga"));
      document.body.append(dialog);
      dialog.showModal();
    });
  }
  async function act(button, path, body) {
    button.disabled = true;
    try {
      const result = await api(path, body);
      state = result.state;
      toast(result.note);
      return true;
    } catch (problem) {
      toast(problem.message);
      button.disabled = false;
      return false;
    }
  }
  const screen = (back, ...nodes) => { atHome = false; show(back, ...nodes); };

  // --- bosh sahifa ---
  async function open() {
    state = await api("api/seller");
    draw();
  }
  function draw() {
    const waiting = { orders: state.orders.filter((o) => o.status === "new").length, products: state.drafts.length };
    const open = Object.keys(TABS).filter((key) => NEEDS[key].some(can));
    if (!open.includes(tab)) tab = open[0];
    const tabs = el("div", { className: "tabs even" }, ...open.map((key) => [key, TABS[key]]).map(([key, label]) =>
      el("button", { type: "button", ariaPressed: String(key === tab), onclick: () => { tab = key; scroll = 0; draw(); } },
        label, waiting[key] > 0 && el("span", { className: "count" }, String(waiting[key])))));
    show(null,
      el("header", { className: "head slim" }, el("div", { className: "bar" },
        el("img", { src: "static/logo.jpg", alt: "AKA MANA VELIK" }),
        el("button", { type: "button", className: "ghost", onclick: leave }, "Rastani ko'rish"))),
      tabs, el("div", { className: "panel" }, ...(tab ? { orders, products, stats, terms }[tab]()
        : [el("p", { className: "empty" }, "Sizga hali imkoniyat ochilmagan. Uni rasta egasi yoqadi.")])));
    atHome = true;
    scrollTo(0, scroll);
  }
  function leave() {
    scroll = scrollY;
    atHome = false;
    openShop();
  }
  const home = () => draw();
  const enter = (view, ...args) => { scroll = scrollY; view(...args); };

  // --- buyurtmalar ---
  const ORDER_ACTIONS = {
    new: [["confirm", "Tasdiqlash", "main"], ["reject", "Rad etish", "side"]],
    confirmed: [["sold", "Olib ketdi", "main"], ["undo", "Bekor bo'ldi", "side"]],
    sold: [["undo", "Sotuvni bekor qilish", "side"]],
  };
  const QUESTIONS = {
    reject: ["Buyurtma rad etilsinmi?", "Xaridorga xabar boradi.", "Rad etish"],
    undo: ["Kelishuv bekor bo'ldimi?", "Mahsulot qoldiqqa qaytadi.", "Bekor qilish"],
  };
  const when = (iso) => new Date(iso).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  function orderCard(order) {
    const stock = state.products.find((p) => p.id === order.product_id)?.stock ?? 0;
    const status = order.status === "confirmed" ? "Tasdiqlangan" : order.status === "sold" ? "Sotilgan"
      : order.preorder ? "Oldindan buyurtma" : "Yangi";
    const run = async (action, button) => {
      if (QUESTIONS[action]) {
        const [title, text, label] = QUESTIONS[action];
        if (!await choose(`#${order.id}: ${title}`, text, [["yes", label, "main"]])) return;
      }
      scroll = scrollY;
      if (await act(button, "api/seller/order", { id: order.id, action })) draw();
    };
    return el("article", { className: "card" },
      el("div", { className: "cardtop" }, el("strong", {}, `#${order.id} ${order.product_name}`),
        el("span", { className: order.status === "new" ? "tag red" : "tag" }, status)),
      el("p", { className: "price" }, price(order)),
      el("p", {}, `${order.name}${order.height ? `, bo'yi ${order.height} sm` : ""}`),
      el("p", {}, order.delivery), el("p", { className: "hint" }, when(order.created_at)),
      order.status === "new" && stock === 0 && el("p", { className: "warn" }, "Qoldiq 0. Tasdiqlash uchun avval mahsulot qoldig'ini yangilang."),
      el("div", { className: "contact" }, el("a", { href: `tel:${order.phone}` }, order.phone),
        order.username && el("button", { type: "button", onclick: () => openLink(`https://t.me/${order.username}`) }, `@${order.username}`)),
      el("div", { className: "acts" }, ...ORDER_ACTIONS[order.status].map(([action, label, look]) =>
        el("button", { type: "button", className: look, onclick: (e) => run(action, e.currentTarget) }, label))));
  }
  function orders() {
    const groups = [["Javob kutmoqda", "new"], ["Tasdiqlangan, olib ketilmagan", "confirmed"], ["Oxirgi sotilganlar", "sold"]]
      .map(([title, status]) => [title, state.orders.filter((o) => o.status === status)]).filter(([, found]) => found.length);
    if (!groups.length) return [el("p", { className: "empty" }, "Hozircha buyurtma yo'q. Yangisi kelsa, bot xabar beradi.")];
    return groups.flatMap(([title, found]) => [el("h2", {}, title), ...found.map(orderCard)]);
  }

  // --- mahsulotlar ---
  function row(item, detail, view) {
    return el("button", { type: "button", className: "row", onclick: () => enter(view, item) }, picture(item),
      el("div", {}, el("strong", {}, item.name || "Nomi aniqlanmadi"), el("span", { className: "price" }, price(item)), el("br"), detail));
  }
  function products() {
    for (const draft of state.drafts) draft.thumb = covers.get(draft.id) || null;
    const list = el("div", { className: "rows" });
    const drawList = (word) => list.replaceChildren(...state.products
      .filter((p) => p.name.toLowerCase().includes(word.trim().toLowerCase()))
      .map((p) => row(p, el("span", { className: p.stock ? "tag" : "tag red" }, `Qoldiq: ${p.stock} dona`), product)));
    drawList("");
    loadCovers();
    return [
      state.drafts.length > 0 && el("h2", {}, "Tasdiq kutmoqda"),
      el("div", { className: "rows", id: "drafts" }, ...state.drafts.map((d) =>
        row(d, el("span", { className: "tag red" }, "Videodan olindi"), draftForm))),
      state.analyzing > 0 && el("p", { className: "warn" }, `${state.analyzing} ta video tahlil qilinyapti.`),
      el("h2", {}, `Katalog, ${state.products.length} ta`),
      state.products.length > 7 && el("label", { className: "f" }, "Qidirish",
        el("input", { id: "search", type: "search", oninput: (e) => drawList(e.target.value) })),
      list,
      !state.products.length && el("p", { className: "empty" }, "Katalog bo'sh. Botga video yuboring yoki mahsulotni qo'lda qo'shing."),
      footer(el("button", { type: "button", className: "main", onclick: () => enter(create) }, "Mahsulot qo'shish")),
    ];
  }
  async function loadCovers() {
    for (const draft of state.drafts) {
      if (covers.has(draft.id)) continue;
      covers.set(draft.id, null);
      try {
        covers.set(draft.id, URL.createObjectURL(await apiFile(`api/seller/draft/${draft.id}/cover`)));
      } catch { continue; } // muqova bo'lmasa, harf qoladi
      if (atHome && tab === "products" && document.activeElement?.id !== "search") { scroll = scrollY; draw(); }
    }
  }
  function product(p) {
    const labels = state.form.labels;
    const run = async (body, button) => {
      if (await act(button, "api/seller/product", { id: p.id, ...body })) home();
    };
    const sold = async (button) => {
      const buyers = state.orders.filter((o) => o.product_id === p.id && o.status !== "sold");
      if (!buyers.length) {
        if (await choose(`${p.name} sotildimi?`, "Qoldiq bittaga kamayadi.", [["yes", "Sotildi", "main"]])) run({ action: "sold" }, button);
        return;
      }
      const buyer = await choose("Kimga sotildi?", "Bu mahsulotga ochiq buyurtma bor.",
        [...buyers.map((o) => [String(o.id), `#${o.id} ${o.name}`]), ["other", "Boshqa xaridorga"]]);
      if (buyer === "other") run({ action: "sold" }, button);
      else if (buyer && await act(button, "api/seller/order", { id: Number(buyer), action: "sold" })) home();
    };
    const hide = async (button) => {
      const waiting = state.orders.filter((o) => o.product_id === p.id && o.status !== "sold").length;
      const text = waiting ? `Unga ${waiting} ta ochiq buyurtma bor.` : "Xaridorlar uni boshqa ko'rmaydi.";
      if (await choose(`${p.name} o'chirilsinmi?`, text, [["yes", "O'chirish", "main"]])) run({ action: "hide" }, button);
    };
    const shown = (field) => {
      const value = p.values[field];
      if (!value) return "Kiritilmagan";
      if (field === "type") return p.type;
      if (field === "brake") return state.form.brakes[value];
      return { price: `${value} so'm`, stock: `${value} dona`, height: `${value} sm` }[field] || value;
    };
    screen(home,
      el("div", { className: "formhead withpic" }, backButton(), picture(p), el("div", {}, el("h1", {}, p.name), el("p", {}, `Qoldiq: ${p.stock} dona`))),
      el("div", { className: "body" },
        el("dl", { className: "specs" }, ...state.form.fields[p.section].filter((f) => f !== "name").map((field) =>
          el("div", { className: ["note", "fits", "video_url"].includes(field) ? "wide" : "" },
            el("dt", {}, labels[field]), el("dd", { className: p.values[field] ? "" : "none" }, shown(field))))),
        el("button", { type: "button", className: "link", onclick: (e) => hide(e.currentTarget) }, "Katalogdan o'chirish")),
      footer(el("button", { type: "button", className: "main", onclick: () => edit(p) }, "Tuzatish"),
        p.stock > 0 && el("button", { type: "button", className: "side", onclick: (e) => sold(e.currentTarget) }, "Sotildi")));
  }

  // --- mahsulot oynasi ---
  const HINTS = {
    price: "Masalan: 2 500 000 yoki 2,5 mln. Bo'sh qolsa, «sotuvchi aytadi» deb yoziladi.",
    height: "Masalan: 167-175. O'lcham o'zgarsa, jadvaldan qayta hisoblanadi.",
    video_url: "Masalan: https://t.me/kanal/12",
  };
  function inputs(section, values) {
    const { fields, labels, types, brakes, required } = state.form;
    const controls = {};
    const nodes = fields[section].map((field) => {
      const options = field === "type" ? types[section] : field === "brake" ? brakes : null;
      const control = options
        ? el("select", { id: field }, el("option", { value: "" }, "Noma'lum"), ...Object.entries(options).map(([value, label]) => el("option", { value }, label)))
        : field === "note" ? el("textarea", { id: field, maxLength: 200 })
          : el("input", { id: field, type: "text", maxLength: 200, autocomplete: "off", inputMode: field === "stock" ? "numeric" : "text" });
      control.value = values[field] || "";
      controls[field] = control;
      return el("label", { className: "f" }, labels[field] + (required.includes(field) ? " *" : ""), control,
        HINTS[field] && el("span", { className: "hint" }, HINTS[field]));
    });
    // Faqat o'zgargan maydon yuboriladi: shu orada sotilgan mahsulot qoldig'i buzilmaydi.
    const changed = () => Object.fromEntries(Object.entries(controls)
      .filter(([field, control]) => control.value.trim() !== (values[field] || "")).map(([field, control]) => [field, control.value]));
    return { nodes, changed };
  }
  function finish(result) {
    state = result.state;
    toast(result.note);
    home();
  }
  function edit(p) {
    const { nodes, changed } = inputs(p.section, p.values);
    screen(() => product(p),
      el("div", { className: "formhead" }, backButton(), el("h1", {}, p.name), el("p", {}, "Tuzatish")),
      submitForm(nodes, "Saqlash", async () => finish(await api("api/seller/product/save", { id: p.id, values: changed() }))));
  }
  function create() {
    let section = "bike";
    const draw = () => {
      const { nodes, changed } = inputs(section, {});
      const pick = el("select", { id: "section", onchange: (e) => { section = e.target.value; draw(); } },
        ...Object.entries(sections).map(([value, label]) => el("option", { value }, label)));
      pick.value = section;
      screen(home,
        el("div", { className: "formhead" }, backButton(), el("h1", {}, "Yangi mahsulot"), el("p", {}, "Videosi bo'lsa, uni botga yuboring")),
        submitForm([el("label", { className: "f" }, "Bo'limi", pick), ...nodes], "Katalogga qo'shish",
          async () => finish(await api("api/seller/product/save", { section, values: changed() }))));
    };
    draw();
  }
  function draftForm(draft) {
    const { nodes, changed } = inputs(draft.section, draft.values);
    const cancel = async (button) => {
      if (!await choose("Karta bekor qilinsinmi?", "Mahsulot katalogga qo'shilmaydi.", [["yes", "Bekor qilish", "main"]])) return;
      if (await act(button, "api/seller/draft", { id: draft.id, action: "cancel" })) home();
    };
    screen(home,
      el("div", { className: "formhead withpic" }, backButton(), picture(draft),
        el("div", {}, el("h1", {}, draft.name || "Yangi mahsulot"), el("p", {}, "Videodan olindi, tekshiring"))),
      submitForm([
        draft.price_heard && el("p", { className: "warn" }, `Narx shu so'zlardan olindi: «${draft.price_heard}»`),
        ...nodes,
        draft.channel && el("p", { className: "warn" }, draft.cards > 1
          ? `Bu videoda yana ${draft.cards - 1} ta karta bor. Hammasi yopilgach, video ${draft.channel} kanaliga chiqadi.`
          : `Tasdiqlasangiz, video ${draft.channel} kanaliga ham chiqadi.`),
        el("button", { type: "button", className: "link", onclick: (e) => cancel(e.currentTarget) }, "Kartani bekor qilish"),
      ].filter(Boolean), "Tasdiqlash", async () =>
        finish(await api("api/seller/draft", { id: draft.id, action: "save", values: changed() }))));
  }

  // --- hisobot ---
  let days = "14";
  function stats() {
    const box = el("div", { ariaLive: "polite" });
    const load = async () => {
      const asked = days;
      try {
        const data = await api(`api/seller/stats?days=${asked}`);
        if (asked === days) box.replaceChildren(...report(data));
      } catch (problem) {
        box.replaceChildren(el("p", { className: "warn" }, problem.message));
      }
    };
    const ways = el("div", { className: "ways three" }, ...["7", "14", "30"].map((value) =>
      el("button", { type: "button", ariaPressed: String(value === days), onclick: (e) => {
        days = value;
        ways.querySelectorAll("button").forEach((b) => { b.ariaPressed = String(b === e.currentTarget); });
        load();
      } }, `${value} kun`)));
    load();
    return [el("h2", {}, "Oxirgi kunlar"), ways, box];
  }
  function report(data) {
    const line = (label, value, note) => el("div", { className: "stat" },
      el("div", {}, el("strong", {}, label), note && el("small", {}, note)), el("b", {}, String(value)));
    const day = data.since && data.since.split("-").reverse().join(".");
    return [
      line("Kirgan odamlar", data.visitors, "Botga yozgan yoki mini appni ochgan"),
      line("Raqam qoldirganlar", data.contacts, `${data.orders} ta buyurtma`),
      line("Sotib olganlar", data.buyers, `${data.sold} ta buyurtma sotilgan`),
      line("Buyurtmasiz sotilgan", data.direct, "«Sotildi» tugmasi bilan, dona"),
      el("p", { className: "hint" }, `${day ? `Kirganlar hisobi ${day} dan boshlangan. ` : "Hali hech kim kirmagan. "}Sotuvchilarning o'z sinovlari qo'shilmaydi.`),
      data.top.length > 0 && el("h2", {}, "Ko'p ko'rilgan mahsulotlar"),
      ...data.top.map((p) => el("div", { className: "stat" }, el("div", {}, el("strong", {}, p.name),
        el("small", {}, `${p.orders} ta buyurtma`)), el("span", {}, `${p.views} kishi`))),
    ].filter(Boolean);
  }

  // --- shartlar ---
  function terms() {
    return [...(can("sellers") ? sellers() : []), ...(can("settings") ? conditions() : [])];
  }
  function conditions() {
    return [
      el("h2", {}, "Xaridorga ko'rinadigan shartlar"),
      ...state.settings.map((item) => el("button", { type: "button", className: "setting", onclick: () => enter(setting, item) },
        el("span", {}, item.label), el("strong", { className: item.value ? "" : "none" }, item.value || "Kiritilmagan"))),
      el("h2", {}, "Faqat botda o'zgaradi"),
      el("p", {}, `Lokatsiya: ${state.location ? "belgilangan" : "belgilanmagan"}`),
      el("p", {}, `Kanal: ${state.channel || "ulanmagan"}`),
      el("p", { className: "hint" }, "Ularni botdagi /sozlamalar buyrug'i orqali almashtiring."),
    ];
  }
  function setting(item) {
    const text = el("textarea", { id: "value", maxLength: 500, value: item.value });
    screen(home,
      el("div", { className: "formhead" }, backButton(), el("h1", {}, item.label)),
      submitForm([el("label", { className: "f" }, "Xaridorga ko'rinadigan matn", text),
        el("p", { className: "hint" }, "Bo'sh qoldirsangiz, «sotuvchi aytadi» deb ko'rinadi.")], "Saqlash",
      async () => finish(await api("api/seller/setting", { key: item.key, value: text.value }))));
  }

  // --- sotuvchilar ---
  function sellers() {
    const about = (s) => s.status === "pending" ? "Tasdiq kutyapti"
      : s.rights.map((right) => state.right_labels[right]).join(", ") || "Imkoniyat berilmagan";
    return [
      el("h2", {}, "Sotuvchilar"),
      ...state.sellers.map((s) => el("button", { type: "button", className: "setting", onclick: () => enter(seller, s) },
        el("strong", {}, s.name), el("span", {}, about(s)))),
      !state.sellers.length && el("p", { className: "hint" }, "Hozircha faqat o'zingiz sotuvchisiz."),
      el("button", { type: "button", className: "side wide", onclick: (e) => { scroll = scrollY; invite(e.currentTarget); } }, "Sotuvchi qo'shish"),
    ].filter(Boolean);
  }
  async function invite(button) {
    button.disabled = true;
    try {
      const { link } = await api("api/seller/team", { action: "invite" });
      screen(home,
        el("div", { className: "formhead" }, backButton(), el("h1", {}, "Sotuvchi qo'shish")),
        el("div", { className: "body" },
          el("p", {}, "Bu havolani yangi sotuvchiga yuboring. U ochgach, sizdan tasdiq so'raladi."),
          el("p", { className: "invite" }, link),
          el("p", { className: "hint" }, "Havola 24 soat amal qiladi va bir marta ishlaydi.")),
        footer(el("button", { type: "button", className: "main",
          onclick: () => openLink(`https://t.me/share/url?url=${encodeURIComponent(link)}`) }, "Telegramda yuborish")));
    } catch (problem) {
      toast(problem.message);
      button.disabled = false;
    }
  }
  function seller(s) {
    const pending = s.status === "pending";
    const send = (body, button) => act(button, "api/seller/team", { id: s.id, ...body });
    const remove = async (button) => {
      const text = pending ? "So'rovi rad etiladi." : "Boshqaruv unga darrov yopiladi.";
      if (await choose(`${s.name} olib tashlansinmi?`, text, [["yes", "Olib tashlash", "main"]]) && await send({ action: "remove" }, button)) home();
    };
    const toggle = async (right, box) => {
      const on = box.checked;
      if (!await send({ action: "right", right, on }, box)) box.checked = !on;
      box.disabled = false;
    };
    const refresh = () => seller(state.sellers.find((other) => other.id === s.id));
    screen(home,
      el("div", { className: "formhead" }, backButton(), el("h1", {}, s.name), s.username && el("p", {}, `@${s.username}`)),
      el("div", { className: "body" },
        ...(pending ? [el("p", {}, "Bu odam taklif havolangizni ochdi va tasdiq kutyapti. Uni tanimasangiz, rad eting.")]
          : [el("p", { className: "hint" }, "Imkoniyat yoqilsa yoki o'chirilsa, darrov kuchga kiradi."),
            ...Object.entries(state.right_labels).map(([right, label]) => el("label", { className: "switch" },
              el("span", {}, label, right === "backup" && el("small", {}, "Ichida hamma xaridorlarning telefoni bor")),
              el("input", { type: "checkbox", checked: s.rights.includes(right), onchange: (e) => toggle(right, e.currentTarget) }))),
            el("button", { type: "button", className: "link", onclick: (e) => remove(e.currentTarget) }, "Sotuvchilikdan olish")])),
      pending && footer(
        el("button", { type: "button", className: "main", onclick: async (e) => { if (await send({ action: "approve" }, e.currentTarget)) refresh(); } }, "Qo'shish"),
        el("button", { type: "button", className: "side", onclick: (e) => remove(e.currentTarget) }, "Rad etish")));
  }

  // Telegramga o'tib qaytganda yangi buyurtmalar ko'rinsin.
  document.addEventListener("visibilitychange", async () => {
    if (document.hidden || !atHome) return;
    try {
      const fresh = await api("api/seller");
      if (!atHome || document.querySelector("dialog")) return;
      state = fresh;
      scroll = scrollY;
      draw();
    } catch { /* eski ma'lumot ko'rinib turadi */ }
  });
  return { open };
}
