function showMessage(message, divId = "signUpMessage", success = false) {
  const box = document.getElementById(divId);
  if (!box) return;
  box.textContent = message;
  box.style.display = "block";
  box.style.opacity = "1";
  box.style.background = success ? "#3d8b52" : "#d9534f";
  box.style.color = "#fff";
}
window.togglePassword = function () {
  const input = document.getElementById("password");
  const icon = document.getElementById("toggleIcon");
  if (!input) return;
  const visible = input.type === "password";
  input.type = visible ? "text" : "password";
  if (icon) icon.src = visible
    ? "../static/images/visibility_24dp_E3E3E3_FILL0_wght400_GRAD0_opsz24.png"
    : "../static/images/visibility_off_24dp_E3E3E3_FILL0_wght400_GRAD0_opsz24.png";
};
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("form");
  const button = document.getElementById("submit");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const identifier = document.getElementById("email")?.value.trim();
    const password = document.getElementById("password")?.value;
    if (!identifier || !password) return showMessage("Enter your email/username and password.");
    const originalText = button?.textContent || "Login";
    if (button) { button.disabled = true; button.textContent = "Signing in..."; }
    try {
      const response = await fetch("/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ username: identifier, password })
      });
      const result = await response.json();
      if (!response.ok || result.status !== "success") {
        showMessage(result.message || "Unable to sign in. Check your details.");
        return;
      }
      showMessage("Login successful. Redirecting...", "signUpMessage", true);
      window.location.assign(result.redirect || "/chat.html");
    } catch (error) {
      console.error("Login request failed:", error);
      showMessage("A connection error occurred. Please try again.");
    } finally {
      if (button) { button.disabled = false; button.textContent = originalText; }
    }
  });
});
