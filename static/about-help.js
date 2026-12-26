/* t154u: shared renderer for the About / help popups.
   Content is a list of sections: [{ h: "Bold subtitle", items: ["bullet", ...] }, ...]
   Text between backticks is rendered as inline <code>. Everything is built with
   DOM nodes and textContent (no innerHTML), so manifest text is never parsed as HTML. */
(function (G) {
  "use strict";
  function inline(node, text) {
    const parts = String(text == null ? "" : text).split("`");
    parts.forEach((p, i) => {
      if (!p) return;
      if (i % 2 === 1 && parts.length > 2) {
        const c = document.createElement("code");
        c.textContent = p;
        node.appendChild(c);
      } else {
        node.appendChild(document.createTextNode(i % 2 === 1 ? "`" + p : p));
      }
    });
  }
  function render(body, sections) {
    if (!body) return;
    body.textContent = "";
    (sections || []).forEach((sec) => {
      if (!sec) return;
      if (sec.h) {
        const h = document.createElement("h4");
        h.className = "sd-about-h";
        inline(h, sec.h);
        body.appendChild(h);
      }
      const items = (sec.items || []).filter((x) => x != null && x !== "");
      if (items.length) {
        const ul = document.createElement("ul");
        ul.className = "sd-about-ul";
        items.forEach((it) => {
          const li = document.createElement("li");
          inline(li, it);
          ul.appendChild(li);
        });
        body.appendChild(ul);
      }
    });
  }
  G.RoomAboutHelp = { render: render, inline: inline };
})(typeof window !== "undefined" ? window : globalThis);
