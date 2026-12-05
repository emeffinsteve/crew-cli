const base = document.body.dataset.base || "/";

function applyLang(lang: string | null) {
  const stored = lang || localStorage.getItem("crew-docs-lang") || "curl";
  document.querySelectorAll<HTMLElement>("[data-code-tabs]").forEach((root) => {
    const panes = [...root.querySelectorAll<HTMLElement>("[data-pane]")];
    const keys = panes.map((pane) => pane.dataset.pane);
    const use = keys.includes(stored) ? stored : keys[0];
    panes.forEach((pane) => {
      pane.hidden = pane.dataset.pane !== use;
    });
    root.querySelectorAll<HTMLButtonElement>("[data-lang]").forEach((button) => {
      button.setAttribute("aria-selected", button.dataset.lang === use ? "true" : "false");
    });
    const vars = root.querySelector<HTMLElement>("[data-vars]");
    if (vars) vars.hidden = use !== "graphql";
  });
}

document.addEventListener("click", (event) => {
  const target = event.target as HTMLElement | null;
  if (!target) return;
  const lang = target.closest<HTMLButtonElement>("[data-lang]");
  if (lang?.dataset.lang) {
    localStorage.setItem("crew-docs-lang", lang.dataset.lang);
    applyLang(lang.dataset.lang);
    window.dispatchEvent(new CustomEvent("crew-lang", { detail: lang.dataset.lang }));
    return;
  }
  const copy = target.closest<HTMLButtonElement>("[data-copy]");
  if (copy) {
    const code = copy.closest(".crew-code")?.querySelector("code");
    const text = code?.innerText || "";
    navigator.clipboard.writeText(text).then(() => {
      const previous = copy.textContent;
      copy.textContent = "Copied";
      window.setTimeout(() => {
        copy.textContent = previous;
      }, 1500);
    }).catch(() => {});
    return;
  }
  if (target.closest("#open-menu")) {
    const drawer = document.getElementById("drawer");
    if (drawer) {
      drawer.hidden = false;
      drawer.querySelector<HTMLElement>("button")?.focus();
    }
    return;
  }
  if (target.closest("#close-menu")) {
    const drawer = document.getElementById("drawer");
    if (drawer) drawer.hidden = true;
    return;
  }
  const md = target.closest<HTMLElement>("[data-copy-md]");
  if (md?.dataset.copyMd) {
    fetch(md.dataset.copyMd)
      .then((res) => res.text())
      .then((text) => navigator.clipboard.writeText(text))
      .then(() => {
        const label = md.querySelector(".crew-btn__label");
        if (!label) return;
        const previous = label.textContent;
        label.textContent = "Copied";
        window.setTimeout(() => {
          label.textContent = previous;
        }, 1500);
      })
      .catch(() => {});
  }
});

document.addEventListener("keydown", (event) => {
  const tag = (event.target as HTMLElement | null)?.tagName;
  const typing = tag === "INPUT" || tag === "TEXTAREA";
  if ((event.key === "k" && (event.metaKey || event.ctrlKey)) || (event.key === "/" && !typing)) {
    event.preventDefault();
    location.href = `${base}search/`;
  }
  if (event.key === "Escape") {
    const drawer = document.getElementById("drawer");
    if (drawer) drawer.hidden = true;
  }
});

function spy() {
  const links = [...document.querySelectorAll<HTMLAnchorElement>(".p-rail a[href^='#']")];
  let current: HTMLAnchorElement | null = null;
  links.forEach((link) => {
    const id = link.getAttribute("href")?.slice(1);
    const heading = id ? document.getElementById(id) : null;
    if (heading && heading.getBoundingClientRect().top < 140) current = link;
  });
  links.forEach((link) => link.setAttribute("aria-current", link === (current || links[0]) ? "true" : "false"));
}

const osLabels: Record<string, string> = { mac: "macOS", windows: "Windows", linux: "Linux" };

function detectOs(): "mac" | "windows" | "linux" {
  const blob = `${navigator.platform || ""} ${navigator.userAgent || ""}`;
  if (/Win/i.test(blob)) return "windows";
  if (/Mac|iPhone|iPad/i.test(blob)) return "mac";
  return "linux";
}

function selectOs(card: HTMLElement, os: string) {
  const cmd = card.dataset[`cmd${os.charAt(0).toUpperCase()}${os.slice(1)}`];
  const code = card.querySelector<HTMLElement>("[data-install-cmd]");
  const label = card.querySelector<HTMLElement>("[data-os-label]");
  if (code && cmd) code.textContent = cmd;
  if (label) label.textContent = osLabels[os] || os;
  card.querySelectorAll<HTMLButtonElement>("[data-os]").forEach((button) => {
    button.setAttribute("aria-selected", button.dataset.os === os ? "true" : "false");
  });
}

document.querySelectorAll<HTMLElement>("[data-install-card]").forEach((card) => {
  selectOs(card, detectOs());
  card.querySelectorAll<HTMLButtonElement>("[data-os]").forEach((button) => {
    button.addEventListener("click", () => {
      if (button.dataset.os) selectOs(card, button.dataset.os);
    });
  });
});

window.addEventListener("scroll", spy, { passive: true });
applyLang(new URLSearchParams(location.search).get("lang"));
window.setTimeout(spy, 50);
