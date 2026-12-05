const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("app launches are stopped while normal links and frame URLs still work", () => {
  class Element {
    constructor(tagName) { this.tagName = tagName; this.attrs = {}; }
    setAttribute(name, value) { this.attrs[name.toLowerCase()] = value; }
    getAttribute(name) { return this.attrs[name.toLowerCase()] ?? null; }
  }
  class IFrame extends Element {
    set src(value) { this.setAttribute("src", value); }
  }
  class Frame extends IFrame {}
  class Anchor extends Element {
    click() { this.clicked = true; }
  }
  const events = {};
  const document = {addEventListener(name, handler) { events[name] = handler; }};
  const window = {HTMLIFrameElement: IFrame, HTMLFrameElement: Frame,
    navigation: document, open(url) { return url; }};
  const dir = path.join(__dirname, "../extensions/no-app-popup-ext");
  const manifest = JSON.parse(fs.readFileSync(path.join(dir, "manifest.json"), "utf8"));
  const [contentScript] = manifest.content_scripts;
  assert.equal(contentScript.world, "MAIN");
  assert.equal(contentScript.run_at, "document_start");
  vm.runInNewContext(fs.readFileSync(path.join(dir, contentScript.js[0]), "utf8"),
    {window, document, Element, HTMLAnchorElement: Anchor});

  const iframe = new IFrame("IFRAME");
  const frame = new Frame("FRAME");
  const anchor = new Anchor("A");
  iframe.src = "jsbridge://open?token=private-value";
  frame.setAttribute("SRC", "intent://test");
  assert.equal(iframe.getAttribute("src"), null);
  assert.equal(frame.getAttribute("src"), null);
  iframe.src = "/ordinary";
  assert.equal(iframe.getAttribute("src"), "/ordinary");
  assert.equal(window.open("cxstudy://test"), null);
  assert.equal(window.open("https://example.com/"), "https://example.com/");
  anchor.setAttribute("href", "cxstudy://test");
  anchor.click();
  assert.equal(anchor.clicked, undefined);
  let cancelled = 0;
  events.click({composedPath: () => [anchor], preventDefault() { cancelled++; }, stopImmediatePropagation() {}});
  events.navigate({cancelable: true, destination: {url: "intent://test"}, preventDefault() { cancelled++; }});
  assert.equal(cancelled, 2);
  anchor.setAttribute("href", "mailto:example@example.com");
  anchor.click();
  assert.equal(anchor.clicked, true);
  assert.equal(window.__xxtNoAppGuard.blocked.length, 6);
  assert.ok(!JSON.stringify(window.__xxtNoAppGuard.blocked).includes("private-value"));
});
