// JobTrust frontend: plain JavaScript, no framework.
"use strict";

function daysAgo(n) {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

// Fictional companies, for trying the app.
const SAMPLES = [
  {
    description:
      "Backend Engineer (Python)\n" +
      "BrightLeaf Analytics builds reporting tools for regional hospitals.\n" +
      "What you will do:\n" +
      "- Design and maintain REST APIs in Python (FastAPI) backed by PostgreSQL.\n" +
      "- Write tests and review pull requests with a team of six engineers.\n" +
      "- Work with our data team on HIPAA-compliant data pipelines.\n" +
      "Requirements: 2+ years of Python, SQL, Git. Docker is a plus.\n" +
      "Salary: $95,000 - $120,000 per year plus health insurance and 20 days paid leave.\n" +
      "Hiring process: 30 minute call, 90 minute technical interview, team meet.\n" +
      "We are an equal opportunity employer and hire regardless of age, marital status, disability or pregnancy.",
    company_name: "BrightLeaf Analytics",
    company_website: "https://brightleaf-analytics.com",
    apply_link: "https://jobs.lever.co/brightleaf-analytics/backend-engineer",
    country: "US",
    state: "Colorado",
    posted_date: daysAgo(5),
  },
  {
    description:
      "Sales Executive - Denver office\n" +
      "Northpeak Supplies is hiring a sales executive for B2B office supplies.\n" +
      "Responsibilities: call leads, visit clients, meet monthly targets.\n" +
      "Applicants must mention their date of birth and marital status in the resume.\n" +
      "Age limit: 22-30 years.\n" +
      "Before the first interview, complete an unpaid sales plan assignment for our product line; it usually takes 2 days.\n" +
      "Attractive incentives. Send your CV today.",
    company_name: "Northpeak Supplies",
    company_website: "https://northpeak-supplies.com",
    apply_link: "https://northpeak-supplies.com/careers/sales-executive",
    country: "US",
    state: "Colorado",
    posted_date: daysAgo(60),
  },
  {
    description:
      "We are hiring for work from home data entry jobs. No experience required. Earn $500 per day " +
      "working from home part time or full time. Only basic computer knowledge and internet connection " +
      "needed. Flexible hours, work at your own pace. Students, housewives and freshers can apply. " +
      "Daily payment guaranteed. Limited seats available, apply now and start earning today.",
    company_name: "Global Hiring Solutions",
    company_website: "global-hiring-solutions-jobs.xyz",
    apply_link: "http://global-hiring-solutions-jobs.xyz/register",
    country: "India",
    state: "Maharashtra",
    posted_date: "",
  },
];

const $ = (id) => document.getElementById(id);
const form = $("job-form");
const FIELDS = ["description", "company_name", "company_website", "apply_link", "country", "state", "posted_date"];

document.querySelectorAll("[data-sample]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const s = SAMPLES[Number(btn.dataset.sample)];
    FIELDS.forEach((f) => { $(f).value = s[f] || ""; });
    $("description").focus();
  });
});

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else node.setAttribute(k, v);
  }
  for (const c of children) {
    if (c === null || c === undefined) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

function bandClass(band) {
  return { "Low Risk": "low", "Caution": "caution", "High Risk": "high" }[band] || "none";
}

function sourceLink(src) {
  if (!src || !/^https?:\/\//.test(src)) return null;
  return el("a", { href: src, target: "_blank", rel: "noopener noreferrer" }, "source");
}

function evidenceList(items) {
  if (!items || !items.length) return null;
  return el("ul", { class: "evidence" }, ...items.map((t) => el("li", {}, t)));
}

function render(data) {
  $("result").hidden = false;

  const score = data.trust_score;
  $("score-num").textContent = score === null ? "?" : Math.round(score);
  const gauge = $("gauge");
  gauge.style.setProperty("--pct", score === null ? 0 : score);
  gauge.style.setProperty("--col", `var(--${bandClass(data.band) === "none" ? "unknown" : bandClass(data.band)})`);
  const band = $("band");
  band.textContent = data.band;
  band.className = "band " + bandClass(data.band);
  $("notes").replaceChildren(...data.notes.map((n) => el("li", {}, n)));

  $("pillars").replaceChildren(
    ...data.pillars.map((p) => {
      const w = data.weights_used[p.name];
      return el("div", { class: "pillar" },
        el("div", { class: "name" }, p.name),
        el("div", { class: "val" }, p.known ? Math.round(p.score) : "Unknown"),
        el("div", { class: "w" }, w !== undefined ? `weight ${Math.round(w * 100)}%` : "not counted"),
        p.note ? el("div", { class: "pnote" }, p.note) : null
      );
    })
  );

  const ded = $("deductions");
  if (!data.deductions.length) {
    ded.replaceChildren(el("p", { class: "none-found" }, "No risk signals found by the checks that could run."));
  } else {
    ded.replaceChildren(
      ...data.deductions.map((d) =>
        el("div", { class: "deduction" },
          el("div", { class: "head" },
            el("span", {}, `${d.pillar}: ${d.check}`),
            el("span", { class: "pts" }, d.pillar === "Legitimacy" ? "signal" : `-${Math.round(d.points * 10) / 10}`)
          ),
          el("p", {}, d.reason, " ", sourceLink(d.source)),
          evidenceList(d.evidence)
        )
      )
    );
  }

  $("unknown-count").textContent = data.unknown_checks.length;
  $("unknown-list").replaceChildren(
    ...data.unknown_checks.map((u) => el("li", {}, el("strong", {}, `${u.pillar}: ${u.check}. `), u.reason))
  );

  $("all-checks").replaceChildren(
    ...data.pillars.flatMap((p) =>
      p.checks.map((c) =>
        el("div", { class: "check" },
          el("span", { class: "pill " + c.status }, c.status),
          el("strong", {}, `${p.name}: ${c.name}. `),
          c.reason, " ", sourceLink(c.source),
          evidenceList(c.evidence)
        )
      )
    )
  );

  $("disclaimer").textContent = data.disclaimer;
  $("result").scrollIntoView({ behavior: "smooth", block: "start" });
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = $("form-error");
  err.hidden = true;
  const payload = {};
  FIELDS.forEach((f) => { payload[f] = $(f).value.trim(); });
  if (payload.description.length < 30) {
    err.textContent = "Please paste the job description (at least 30 characters).";
    err.hidden = false;
    $("description").focus();
    return;
  }
  if (!payload.company_name) {
    err.textContent = "Please enter the company name.";
    err.hidden = false;
    $("company_name").focus();
    return;
  }
  if (!payload.posted_date) payload.posted_date = null;

  const btn = $("submit");
  btn.disabled = true;
  btn.textContent = "Checking... (online lookups can take a few seconds)";
  try {
    const res = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      const msg = Array.isArray(data.detail)
        ? data.detail.map((d) => `${d.loc.slice(-1)[0]}: ${d.msg}`).join("; ")
        : data.detail || "Something went wrong.";
      throw new Error(msg);
    }
    render(data);
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = "Check posting";
  }
});
