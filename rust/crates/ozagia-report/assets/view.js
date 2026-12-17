
(function () {
  "use strict";
  var data = JSON.parse(document.getElementById("view-data").textContent);
  var byId = new Map();
  data.nodes.forEach(function (node) { byId.set(String(node.id), node); });
  var body = document.getElementById("inspector-body");

  function row(label, value) {
    var dt = document.createElement("dt");
    dt.textContent = label;
    var dd = document.createElement("dd");
    dd.textContent = value;
    var fragment = document.createDocumentFragment();
    fragment.appendChild(dt);
    fragment.appendChild(dd);
    return fragment;
  }

  function show(id) {
    var node = byId.get(String(id));
    if (!node) { return; }
    document.querySelectorAll("[data-node].selected").forEach(
      function (element) { element.classList.remove("selected"); });
    document.querySelectorAll("[data-node]").forEach(function (element) {
      if (element.getAttribute("data-node") === String(id)) {
        element.classList.add("selected");
      }
    });
    body.replaceChildren();
    var dl = document.createElement("dl");
    dl.appendChild(row("ID", String(node.id)));
    dl.appendChild(row("Type", String(node.type)));
    if (node.raw_type && node.raw_type !== node.type) {
      dl.appendChild(row("Raw type", String(node.raw_type)));
    }
    dl.appendChild(row("Label", String(node.label)));
    dl.appendChild(row("Group", String(node.group)));
    dl.appendChild(row("Key", String(node.key)));
    dl.appendChild(row("Weight", String(node.weight)));
    body.appendChild(dl);
    var heading = document.createElement("h3");
    heading.textContent = "Attributes";
    body.appendChild(heading);
    var pre = document.createElement("pre");
    pre.textContent = JSON.stringify(node.attrs || {}, null, 2);
    body.appendChild(pre);
  }

  function activate(element) {
    var id = element.getAttribute("data-node");
    if (id !== null) { show(id); }
  }

  document.querySelectorAll("[data-node]").forEach(function (element) {
    element.addEventListener("click", function () { activate(element); });
    element.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        activate(element);
      }
    });
  });
})();
