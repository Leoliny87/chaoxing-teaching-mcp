// The activity page can open the mobile app from a link, a frame or window.open().
(() => {
  "use strict";
  if (window.__xxtNoAppGuard) return;

  const appScheme = /^\s*(cxstudy|jsbridge|intent):/i;
  const blocked = [];
  function block(kind, url) {
    const match = appScheme.exec(String(url));
    if (!match) return false;
    // A custom URL can contain account parameters. Retain only its scheme.
    if (blocked.length >= 32) blocked.shift();
    blocked.push({kind, scheme: match[1].toLowerCase()});
    return true;
  }

  const open = window.open;
  window.open = function (url) {
    return block("window.open", url) ? null : open.apply(this, arguments);
  };

  function guardFrame(frameType, kind) {
    if (!frameType) return;
    const descriptor = Object.getOwnPropertyDescriptor(frameType.prototype, "src");
    if (!descriptor?.configurable || !descriptor.set) return;
    Object.defineProperty(frameType.prototype, "src", {
      ...descriptor,
      set(url) {
        if (!block(kind, url)) descriptor.set.call(this, url);
      }
    });
  }
  guardFrame(window.HTMLIFrameElement, "iframe.src");
  guardFrame(window.HTMLFrameElement, "frame.src");

  const setAttribute = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    if ((this.tagName === "IFRAME" || this.tagName === "FRAME") &&
        String(name).toLowerCase() === "src" && block("frame.setAttribute", value)) return;
    return setAttribute.apply(this, arguments);
  };

  const click = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    if (!block("anchor.click", this.getAttribute("href"))) return click.apply(this, arguments);
  };
  document.addEventListener("click", event => {
    const link = event.composedPath().find(node => node instanceof HTMLAnchorElement);
    if (link && block("anchor", link.getAttribute("href"))) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);

  window.navigation?.addEventListener("navigate", event => {
    if (event.cancelable && block("navigate", event.destination.url)) event.preventDefault();
  });
  window.__xxtNoAppGuard = {blocked};
})();
