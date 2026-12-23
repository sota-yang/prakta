// Runs inside a page the owner comments on. The page has an origin of its
// own, so the shell cannot look into it: it asks here, and only learns which
// element was picked and where it is on screen.
(() => {
  let picking = false;
  let marked = [];
  const style = document.createElement("style");
  style.textContent =
    ".prakta-over{outline:2px solid #0b7a5c!important;outline-offset:2px!important;cursor:crosshair!important}" +
    ".prakta-marked{outline:2px solid #d9622b!important;outline-offset:2px!important}";
  const tell = (message) => parent.postMessage({ prakta: message }, "*");

  function pathTo(element) {
    const parts = [];
    for (let at = element; at && at !== document.body && at.parentElement; at = at.parentElement) {
      const same = [...at.parentElement.children].filter((other) => other.tagName === at.tagName);
      const nth = same.length > 1 ? `:nth-of-type(${same.indexOf(at) + 1})` : "";
      parts.unshift(at.tagName.toLowerCase() + nth);
    }
    return ["body", ...parts].join(" > ");
  }

  function nameOf(element) {
    const said = (element.innerText || element.alt || element.getAttribute("aria-label") || element.title || "").trim();
    const line = said.split("\n").find((part) => part.trim()) || `<${element.tagName.toLowerCase()}>`;
    return line.length > 80 ? `${line.slice(0, 79)}…` : line.trim();
  }

  function mark() {
    document.querySelectorAll(".prakta-marked").forEach((element) => element.classList.remove("prakta-marked"));
    for (const path of marked) {
      try {
        document.querySelector(path)?.classList.add("prakta-marked");
      } catch {
        // A path from an older version of the page need not fit this one.
      }
    }
  }

  const clearOver = () => document.querySelectorAll(".prakta-over").forEach((element) => element.classList.remove("prakta-over"));

  addEventListener("message", (event) => {
    if (event.source !== parent || !event.data || typeof event.data.prakta !== "object") return;
    const { pick, marks } = event.data.prakta;
    if (typeof pick === "boolean") {
      picking = pick;
      if (!picking) clearOver();
    }
    if (Array.isArray(marks)) {
      marked = marks.filter((path) => typeof path === "string");
      mark();
    }
  });
  document.addEventListener("mouseover", (event) => {
    if (!picking) return;
    clearOver();
    if (event.target instanceof Element && event.target !== document.body) event.target.classList.add("prakta-over");
  });
  document.addEventListener(
    "click",
    (event) => {
      if (!picking || !(event.target instanceof Element)) return;
      event.preventDefault();
      event.stopPropagation();
      clearOver();
      const { left, top, width, height } = event.target.getBoundingClientRect();
      tell({ picked: { path: pathTo(event.target), name: nameOf(event.target), left, top, width, height } });
    },
    true,
  );
  document.head.append(style);
  tell({ ready: true });
})();
