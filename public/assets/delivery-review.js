"use strict";
window.KPSDeliveryReview = ({ api, mutation, tr, esc, getUser, getLang }) => {
  const host = document.getElementById("vehicle-review"),
    base = "/api/driver-checks/review";
  if (!host) return;
  let key = "",
    next = 0,
    seq = 0;
  const safe = (x) => esc(String(x ?? "—")),
    btn = (action, label) =>
      `<button type="button" data-vr="${action}">${safe(label)}</button>`;
  const when = (x) =>
    new Date(x).toLocaleString(
      getLang() === "en" ? "en-GB" : "ar-SA-u-ca-gregory",
      { timeZone: "Asia/Riyadh", dateStyle: "short", timeStyle: "short" },
    );
  const metrics = (m) =>
    "capacity" in m
      ? tr("سعة الخزان", "Capacity") + " " + safe(m.capacity)
      : m.odometer_km != null
        ? safe(m.odometer_km)
        : `${tr("البداية", "Start")} ${safe(m.start_odometer)} · ${tr("النهاية", "End")} ${safe(m.end_odometer)} · ${safe(m.liters)} ${tr("لتر", "L")}`;
  const label = (a) =>
    ({
      reading: tr("اعتماد قراءة", "Reading approved"),
      review: tr("مراجعة واعتماد", "Review and approve"),
      reject: tr("رفض مع توضيح", "Reject with reason"),
      correct: tr("تصحيح واعتماد", "Correct and approve"),
      meter: tr("اعتماد العداد الحالي", "Approve current reading"),
      fuel: tr("البنزين", "Fuel"),
      other: tr("أخرى", "Other"),
      "fleet.tank": tr("سعة الخزان", "Tank size"),
      "fleet.odometer": tr("اعتماد عداد", "Meter approval"),
      "vehicle_log.correct": tr("تعديل سجل", "Record edit"),
    })[a] || a;
  const error = (e) => {
    host.querySelector("[role=alert]").textContent = e.message;
  };
  function init(driver) {
    host.innerHTML = `<details class="panel"><summary><strong>${driver ? tr("رفع إشكال لفوزي ومتابعة الرد", "Report a vehicle issue to Fawzi") : tr("مراجعة الوقود والعداد والبلاغات", "Fuel, mileage and cases")}</strong> <span data-count></span></summary>
 <p role="alert" class="form-error"></p><div data-list></div></details>`;
    const box = host.querySelector("details"),
      root = host.querySelector("[data-list]");
    let items = [],
      data;
    const load = async (query = "") => {
      const n = ++seq;
      root.setAttribute("aria-busy", "true");
      try {
        const d = await api(base + "/inbox" + query);
        if (seq !== n || !root.isConnected) return;
        data = d;
        items = [];
        const options = d.rows.map(
          (r) =>
            `<option value="${items.push(r) - 1}">${safe(r.day)} · ${safe(r.plate)} · ${r.status === "open" ? tr("مفتوح", "Open") : tr("سجل سابق", "Previous")}</option>`,
        );
        if (d.assigned && !d.rows.some((r) => r.status === "open"))
          options.unshift(
            `<option selected value="${items.push(d.assigned) - 1}">${tr("قبل فتح الشفت", "Before starting")} · ${safe(d.assigned.plate)}</option>`,
          );
        const notices = d.unassigned || [];
        const pending = d.cases.filter((q) => !q.decision_id);
        host.querySelector("[data-count]").textContent = pending.length
          ? "(" + pending.length + ")"
          : "";
        const filters = `<form data-period class="form-columns"><label>${tr("من", "From")}<input type="date" name="start" required value="${safe(d.start)}"></label><label>${tr("إلى", "To")}<input type="date" name="end" required value="${safe(d.end)}"></label><button type="submit">${tr("عرض وتحديث", "Refresh")}</button></form>`;
        const form =
          driver && options.length
            ? `<form data-issue class="stack"><label>${tr("السيارة والوردية", "Vehicle and shift")}<select name="record">${options.join("")}</select></label><label>${tr("نوع الإشكال", "Issue")}<select name="category"><option value="meter">${tr("العداد", "Meter")}</option><option value="fuel">${label("fuel")}</option><option value="other">${label("other")}</option></select></label><label>${tr("اشرح المشكلة واكتب القراءة الصحيحة أو بيانات الفاتورة", "Explain and enter the reading or receipt details")}<textarea name="message" required minlength="3" maxlength="700"></textarea></label><button type="submit">${tr("رفع لفوزي", "Send to Fawzi")}</button></form>`
            : "";
        const ended = r => ["submitted", "closed"].includes(r?.status);
        function controls(r, q) {
          if (driver || q?.decision_id) return "";
          const i = items.push({ r, q }) - 1,
            actions = [];
          if (ended(r) && !r.multi_vehicle)
            actions.push("correct");
          if (
            q?.category === "meter" &&
            (["open", "closing"].includes(r?.status) || !q.shift_id)
          )
            actions.push("meter");
          if (ended(r) && (!r.last_review || q))
            actions.push("review");
          if (q) actions.push("reject");
          return `<div data-item="${i}">${actions.map((a) => btn(a, label(a))).join(" ")}<div data-edit></div></div>`;
        }
        const cards = d.cases.map((q) => {
          const r = d.rows.find(
            (x) => x.shift_id === q.shift_id && x.vehicle_id === q.vehicle_id,
          );
          return `<article class="panel"><strong>${safe(q.driver_name)} · ${safe(q.plate)} · ${safe(when(q.created_at))}</strong><p>${q.category === "meter" ? tr("العداد", "Meter") : label(q.category)} — ${safe(q.message)}</p>${r ? safe(r.day) + " · " + metrics(r.metrics) : ""}<p>${q.decision_id ? safe(label(q.action)) + " · " + safe(q.actor_name) + " · " + safe(q.reason) + " · " + safe(when(q.decided_at)) : tr("بانتظار فوزي", "Pending review")}</p>${controls(r, q)}</article>`;
        });
        const period = d.rows.filter(r => r.day >= d.start && r.day <= d.end);
        const list = period.filter(ended);
        const active = period.filter(r => !ended(r));
        const submitted = list.filter(r => r.status === "submitted").length;
        const names = [...new Map(period.map(r => [r.driver_id, r.driver_name]))];
        const picker = `<label>${tr("تصفية الورديات بالسائق", "Filter shifts by driver")}<select data-person><option value="">${tr("جميع السائقين", "All drivers")}</option>${names.map(([id,name]) => `<option value="${safe(id)}">${safe(name)}</option>`).join("")}</select></label>`;
        const current = `<details><summary>${tr("مفتوحة أو قيد الإقفال", "Open or closing")} (${active.length})</summary>${active.map(r => `<p data-driver="${safe(r.driver_id)}">${safe(r.day)} · ${safe(r.driver_name)} · ${safe(r.plate)} · ${metrics(r.metrics)}</p>`).join("")}</details>`;
        const outstanding = list.filter((r) => !r.last_review);
        const daily = list.map((r) => {
          const m = r.metrics;
          const alerts = [
            !r.fills &&
              !r.multi_vehicle &&
              !Number(m.liters) &&
              tr("دون تعبئة مسجلة", "No recorded refuel"),
            !r.multi_vehicle && r.deliveries && !(m.actual_distance > 0)
              ? tr("راجع العداد", "Check meter")
              : "",
            m.actual_distance > 1000 && tr("مسافة مرتفعة", "High distance"),
            m.fuel_alert && tr("راجع المبلغ والكمية", "Check cost and litres"),
          ].filter(Boolean);
          return `<details class="panel" data-driver="${safe(r.driver_id)}"><summary>${safe(r.day)} · ${safe(r.driver_name)} · ${safe(r.plate)} · ${r.status === "submitted" ? tr("مرسلة", "Submitted") : tr("مقفلة", "Closed")} · ${r.last_review ? tr("تمت المراجعة", "Reviewed") : tr("بانتظار المراجعة", "Pending")} ${alerts.join(" · ")}</summary><p>${metrics(m)} · ${safe(m.actual_distance)} ${tr("كم", "km")} · ${safe(r.amount)} ${tr("ريال", "SAR")} · ${safe(r.deliveries)} ${tr("توصيلة بالوردية", "shift deliveries")}</p>${controls(r, null)}</details>`;
        });
        const history = d.history || [],
          totals = new Map();
        for (const h of history) {
          const v = totals.get(h.actor_id) || {
            name: h.actor_name,
            edits: 0,
            checks: 0,
            denied: 0,
          };
          if (["review", "reading"].includes(h.action)) v.checks++;
          else if (h.action === "reject") v.denied++;
          else v.edits++;
          totals.set(h.actor_id, v);
        }
        const report =
          getUser().role === "owner"
            ? `<details><summary>${tr("تقرير المالك حسب تاريخ الإجراء", "Owner report by action date")} (${history.length})</summary>
 ${[...totals.values()].map((v) => `<p><strong>${safe(v.name)}</strong> · ${tr("تعديلات", "Edits")} ${v.edits} · ${tr("مراجعات دون تعديل", "Reviews")} ${v.checks} · ${tr("رفض", "Rejected")} ${v.denied}</p>`).join("")}
 ${history.map((h) => `<article class="panel"><b>${safe(h.actor_name)} · ${safe(label(h.action))}</b><p>${safe(when(h.created_at))} · ${safe(h.driver_name)} · ${safe(h.plate)}</p><p>${tr("قبل", "Before")} ${metrics(h.original)}<br>${tr("بعد", "After")} ${metrics(h.approved)}</p>${safe(h.reason)}</article>`).join("")}</details>`
            : "";
        const vehicles = new Map(d.rows.map((r) => [r.vehicle_id, r]));
        const tanks =
          driver || !vehicles.size
            ? ""
            : `<details class="panel"><summary>${tr("سعات خزانات السيارات", "Vehicle fuel capacities")}</summary><p>${tr("اعتمد السعة من مواصفات المركبة. عند غيابها يطبق حد احترازي 100 لتر.", "Use verified tank specifications. Without a value the input limit is 100 L.")}</p><form data-tank class="stack"><select name="car" required>${[...vehicles.values()].map((r) => `<option value="${items.push(r) - 1}">${safe(r.plate)} · ${safe(r.capacity)} L</option>`).join("")}</select><label>${tr("السعة باللتر", "Tank litres")}<input name="liters" type="number" min="1" max="100" required></label><label>${tr("مرجع السعة", "Specification source")}<input name="source" minlength="3" maxlength="300" required></label><button type="submit">${tr("اعتماد السعة", "Confirm capacity")}</button></form></details>`;
        root.innerHTML =
          tanks +
          filters +
          form +
          report +
          `<h3>${tr("البلاغات", "Issues")} · ${pending.length + notices.length} ${tr("معلّقة", "pending")}</h3>` +
          notices.map(n => `<article class="panel"><strong>${safe(n.driver_name)} · ${safe(n.day)} · ${tr("دون إسناد سيارة","No assigned car")}</strong><p>${safe(n.message)} · ${safe(when(n.created_at))}</p><form class="stack" data-notice="${safe(n.id)}"><label>${tr("نتيجة مراجعة العداد","Meter review result")}<textarea name="reason" required minlength="3" maxlength="500"></textarea></label><button type="submit">${tr("توثيق المراجعة دون تعديل","Record review without editing")}</button></form></article>`).join("") +
          cards.join("") +
          (driver
            ? ""
            : `<h3>${tr("وردية بانتظار المراجعة", "Pending shifts")} ${outstanding.length} / ${list.length}</h3>` +
              `<p>${tr("مرسلة", "Submitted")} ${submitted} · ${tr("مقفلة", "Closed")} ${list.length-submitted} · ${tr("اعتماد المركبة لا يغيّر التقفيلة المالية.", "Vehicle approval does not settle cash.")}</p>` +
              picker + current + daily.join(""));
        const person = root.querySelector("[data-person]");
        if (person) person.onchange = () => {
          for (const el of root.querySelectorAll("[data-driver]"))
            el.hidden = !!person.value && el.dataset.driver !== person.value;
        };
      } catch (e) {
        if (root.isConnected) error(e);
      } finally {
        root.removeAttribute("aria-busy");
      }
    };
    box.ontoggle = () => {
      if (box.open && !data) load();
    };
    root.onclick = (e) => {
      const b = e.target.closest("[data-vr]");
      if (!b) return;
      const card = b.closest("[data-item]"),
        item = items[card.dataset.item],
        a = b.dataset.vr,
        m = item.r?.metrics || {};
      const field = (name, text, val = "", max = 9999999, step = 1) =>
        `<label>${text}<input type="number" name="${name}" value="${safe(val ?? "")}" min="0" max="${max}" step="${step}" required></label>`;
      card.querySelector("[data-edit]").innerHTML =
        `<form class="stack" data-decision="${a}">${a === "meter" ? field("meter", tr("قراءة العداد الفعلية الآن", "Current odometer")) : a === "correct" ? field("start_odometer", tr("عداد البداية", "Start"), m.start_odometer) + field("end_odometer", tr("عداد النهاية", "End"), m.end_odometer) + field("liters", tr("مجموع اللترات وفق الفواتير", "Total litres from receipts"), m.liters, 10000, 0.01) : ""}<label>${tr("السبب أو نتيجة المطابقة", "Reason or verification result")}<textarea name="reason" required minlength="3" maxlength="500"></textarea></label><label><input type="checkbox" required> ${tr("راجعت بيانات السيارة والوردية وأعتمد الإجراء باسمي", "I verified and authorize this decision")}</label><button type="submit">${label(a)}</button></form>`;
    };
    root.onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target,
        fd = new FormData(f),
        v = Object.fromEntries(fd),
        b = f.querySelector("button[type=submit]");
      if (b.disabled) return;
      const msg = box.querySelector("[role=alert]");
      msg.textContent = "";
      if (f.hasAttribute("data-period"))
        return load("?" + new URLSearchParams(fd));
      b.disabled = true;
      try {
        if (f.hasAttribute("data-notice")) {
          await mutation(base + "/notice-check", {notice_id:f.dataset.notice,reason:v.reason.trim()});
        } else if (f.hasAttribute("data-tank")) {
          const car = items[v.car];
          await mutation(base + "/tank", {
            vehicle_id: car.vehicle_id,
            revision: Number(car.card_revision),
            liters: Number(v.liters),
            source: v.source,
          });
        } else if (f.hasAttribute("data-issue")) {
          const r = items[v.record];
          await mutation(base + "/issues", {
            shift_id: r.shift_id || null,
            vehicle_id: r.vehicle_id,
            category: v.category,
            message: v.message,
          });
        } else {
          const { r, q } = items[f.closest("[data-item]").dataset.item],
            a = f.dataset.decision,
            x = r || q,
            reason = v.reason.trim();
          const body = {
            action: a,
            version: r?.version || q.card_version,
            case_id: q?.id || null,
            shift_id: x.shift_id || null,
            vehicle_id: x.vehicle_id,
            driver_id: x.driver_id,
            reason,
          };
          if (a === "meter") body.meter = Number(v.meter);
          if (a === "correct")
            body.correction = {
              revision: r.revision,
              start_odometer: Number(v.start_odometer),
              end_odometer: Number(v.end_odometer),
              liters: v.liters,
              full_start: !!r.metrics.full_start,
              full_end: !!r.metrics.full_end,
              notes: r.metrics.notes || "",
              reason,
            };
          await mutation(base + "/decisions", body);
        }
        msg.textContent = driver
          ? tr("تم رفع البلاغ. تابع الرد هنا.", "Sent. Check here for a reply.")
          : tr("تم توثيق القرار", "Decision recorded");
        await load("?start=" + data.start + "&end=" + data.end);
      } catch (x) {
        error(x);
        msg.scrollIntoView({ block: "nearest" });
      } finally {
        b.disabled = false;
      }
    };
  }
  return async () => {
    const u = getUser(),
      id = [u?.id, u?.role, u?.brand_id, getLang(), u?.branch_ids].join(":");
    if (id !== key) {
      seq++;
      host.replaceChildren();
      host.hidden = true;
      key = id;
      next = 0;
    }
    if (
      !u ||
      !["driver", "admin", "owner"].includes(u.role) ||
      document.hidden ||
      Date.now() < next
    )
      return;
    next = Date.now() + 60000;
    if (u.role === "driver") {
      if (!host.children.length) init(true);
      host.hidden = false;
      return;
    }
    try {
      const d = await api(base + "/pending");
      if (id !== key) return;
      host.hidden = !d.enabled;
      if (!d.enabled) {
        host.replaceChildren();
        return;
      }
      if (!host.children.length) init(false);
      host.querySelector("[data-count]").textContent = d.pending
        ? "(" + d.pending + ")"
        : "";
    } catch (e) {
      if (id === key) {
        host.hidden = true;
        host.replaceChildren();
      }
    }
  };
};
