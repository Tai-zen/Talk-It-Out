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
    const firstName = document.getElementById("firstname")?.value.trim();
    const lastName = document.getElementById("lastname")?.value.trim();
    const email = document.getElementById("email")?.value.trim();
    const password = document.getElementById("password")?.value;
    const accepted = document.getElementById("terms")?.checked;
    if (!accepted) return showMessage("You must agree to the Terms and Conditions.");
    if (!firstName || !lastName || !email || !password) return showMessage("Please complete all required fields.");
    if (password.length < 8) return showMessage("Use a password with at least 8 characters.");
    const originalText = button?.textContent || "Sign Up";
    if (button) { button.disabled = true; button.textContent = "Creating account..."; }
    try {
      const response = await fetch("/register", {
        method: "POST", headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ firstname: firstName, lastname: lastName, email, password })
      });
      const result = await response.json();
      if (!response.ok || result.status !== "success") {
        showMessage(result.message || "Unable to create your account.");
        return;
      }
      showMessage("Account created successfully. Redirecting...", "signUpMessage", true);
      window.location.assign(result.redirect || "/chat.html");
    } catch (error) {
      console.error("Registration request failed:", error);
      showMessage("A connection error occurred. Please try again.");
    } finally {
      if (button) { button.disabled = false; button.textContent = originalText; }
    }
  });
});
