(function () {
  var toggle = document.getElementById("chat-toggle");
  var panel = document.getElementById("chat-panel");
  var closeBtn = document.getElementById("chat-close");
  var log = document.getElementById("chat-log");
  var form = document.getElementById("chat-form");
  var input = document.getElementById("chat-input");
  var send = document.getElementById("chat-send");
  var history = [];
  var busy = false;

  function add(role, text) {
    var p = document.createElement("p");
    p.className = "msg " + role;
    p.textContent = text; // textContent: HTML биш, зөвхөн текст болгон харуулна
    log.appendChild(p);
    log.scrollTop = log.scrollHeight;
    return p;
  }

  function open() {
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    toggle.hidden = true;
    input.focus();
  }

  function close() {
    panel.hidden = true;
    toggle.hidden = false;
    toggle.setAttribute("aria-expanded", "false");
    toggle.focus();
  }

  toggle.addEventListener("click", open);
  closeBtn.addEventListener("click", close);
  panel.addEventListener("keydown", function (e) {
    if (e.key === "Escape") close();
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      form.requestSubmit();
    }
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var text = input.value.trim();
    if (!text || busy) return;
    busy = true;
    send.disabled = true;
    input.value = "";
    add("user", text);
    var wait = add("bot wait", "Бичиж байна…");

    fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, history: history })
    })
      .then(function (r) {
        return r.json().catch(function () { return {}; });
      })
      .then(function (data) {
        var reply = data.reply || data.error || "Одоогоор хариулж чадсангүй. Түр хүлээгээд дахин оролдоно уу.";
        wait.className = "msg bot";
        wait.textContent = reply;
        if (data.reply) {
          history.push({ role: "user", content: text }, { role: "assistant", content: reply });
          history = history.slice(-6);
        }
      })
      .catch(function () {
        wait.className = "msg bot";
        wait.textContent = "Холболт тасарлаа. Түр хүлээгээд дахин оролдоно уу.";
      })
      .then(function () {
        busy = false;
        send.disabled = false;
        log.scrollTop = log.scrollHeight;
        input.focus();
      });
  });
})();
