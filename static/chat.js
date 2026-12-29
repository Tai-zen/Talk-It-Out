const socket = typeof window.io === "function" ? window.io({ transports: ["websocket", "polling"] }) : null;

function appendMessage(text, role) {
  const chat = document.getElementById("chatbox");
  if (!chat) return null;
  const message = document.createElement("div");
  message.className = "message " + (role === "user" ? "user" : "bot");
  message.textContent = String(text ?? "");
  chat.appendChild(message);
  chat.scrollTop = chat.scrollHeight;
  return message;
}

window.send = async function () {
  const input = document.getElementById("userInput");
  const button = document.getElementById("send");
  const message = input?.value.trim();
  if (!message || !input) return;
  appendMessage(message, "user");
  input.value = "";
  if (button) button.disabled = true;
  const pending = appendMessage("Thinking...", "bot");
  try {
    const response = await fetch("/chat.html", {
      method: "POST", headers: { "Content-Type": "application/json" },
      credentials: "same-origin", body: JSON.stringify({ msg: message })
    });
    const result = await response.json();
    if (pending) pending.textContent = result.reply || result.error || "I couldn't prepare a response.";
    if (response.status === 401) { window.location.assign("/login.html"); return; }
    if (result.chat_count !== undefined && window.updateChatHeader) {
      window.updateChatHeader({ is_premium: result.is_premium, chat_count: result.chat_count, chat_limit: result.chat_limit });
    }
  } catch (error) {
    console.error("Chat request failed:", error);
    if (pending) pending.textContent = "Connection error. Please try again.";
  } finally {
    if (button) button.disabled = false;
    input?.focus();
  }
};

window.updateChatHeader = function (data) {
  const header = document.querySelector(".chat-header");
  if (!header || !data) return;
  const title = document.createElement("span");
  title.textContent = " 🧠 T I O - Talk It Out";
  const status = document.createElement("span");
  status.style.marginLeft = "15px";
  status.style.fontSize = "0.8rem";
  status.style.fontWeight = "normal";
  const remaining = Math.max(0, (data.chat_limit || 0) - (data.chat_count || 0));
  status.textContent = data.is_premium ? "Premium · Unlimited" : `Free · ${remaining}/${data.chat_limit || 0} left`;
  header.replaceChildren(title, status);
};

window.reportLastMessage = function () {
  const messages = [...document.querySelectorAll("#chatbox > .message")];
  if (messages.length < 2 || !socket) return alert("There is no message pair to report right now.");
  const lastBot = messages[messages.length - 1];
  const lastUser = messages[messages.length - 2];
  if (!lastBot.classList.contains("bot") || !lastUser.classList.contains("user")) {
    return alert("Send a message and wait for the reply before reporting it.");
  }
  if (confirm("Report the last response for human review?")) {
    socket.emit("report_message", { user_msg: lastUser.textContent, bot_reply: lastBot.textContent });
  }
};
if (socket) {
  socket.on("report_confirmed", (data) => alert(data?.message || "Report received."));
  socket.on("connect_error", (error) => console.warn("Report service unavailable:", error.message));
}

window.startListening = function () {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) return alert("Voice input is not supported by this browser.");
  const recognition = new SpeechRecognition();
  recognition.lang = "en-US";
  recognition.onresult = (event) => {
    const input = document.getElementById("userInput");
    if (input) { input.value = event.results[0][0].transcript; window.send(); }
  };
  recognition.onerror = () => alert("Voice input could not be started. Please try again.");
  recognition.start();
};

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("userInput")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); window.send(); }
  });
  fetch("/premium_status", { credentials: "same-origin" })
    .then((response) => response.ok ? response.json() : null)
    .then((data) => data && window.updateChatHeader(data))
    .catch((error) => console.warn("Could not load chat status:", error));
});
