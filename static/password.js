function showMessage(message, success = true) {
  const box = document.getElementById("resetMessage");
  if (!box) return;
  box.textContent = message;
  box.classList.remove("hidden", "error", "success");
  box.classList.add(success ? "success" : "error");
}

document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("resetForm");
  const button = document.getElementById("resetPasswordBtn");
  const emailInput = document.getElementById("email");
  if (!form) return;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const email = emailInput?.value.trim();
    if (!email) return showMessage("Please enter your email address.", false);
    const original = button?.textContent || "Send Reset Link";
    if (button) { button.disabled = true; button.textContent = "Sending..."; }
    try {
      const response = await fetch("/forgot-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ email })
      });
      const result = await response.json();
      showMessage(result.message || "Please try again.", response.ok);
      if (response.ok && emailInput) emailInput.value = "";
    } catch (error) {
      console.error("Password reset request failed:", error);
      showMessage("A connection error occurred. Please try again.", false);
    } finally {
      if (button) { button.disabled = false; button.textContent = original; }
    }
  });
});
