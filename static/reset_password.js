document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("newPasswordForm");
  const button = document.getElementById("updatePasswordBtn");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const password = document.getElementById("newPassword").value;
    const token = document.getElementById("resetToken").value;
    const message = document.getElementById("resetMessage");
    if (password.length < 8) {
      message.textContent = "Use a password with at least 8 characters.";
      message.classList.remove("hidden", "success");
      message.classList.add("error");
      return;
    }
    const original = button.textContent;
    button.disabled = true;
    button.textContent = "Updating...";
    try {
      const response = await fetch("/reset-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ token, password })
      });
      const result = await response.json();
      message.textContent = result.message || "Please try again.";
      message.classList.remove("hidden", "success", "error");
      message.classList.add(response.ok ? "success" : "error");
      if (response.ok) form.reset();
    } catch (error) {
      console.error("Password update failed:", error);
      message.textContent = "A connection error occurred. Please try again.";
      message.classList.remove("hidden", "success");
      message.classList.add("error");
    } finally {
      button.disabled = false;
      button.textContent = original;
    }
  });
});
