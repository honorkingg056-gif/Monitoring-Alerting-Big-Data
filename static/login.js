const form = document.querySelector("#login-form");
const message = document.querySelector("#form-message");
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  message.className = "form-message";
  message.textContent = "Memeriksa akun…";
  try {
    const response = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: document.querySelector("#username").value, password: document.querySelector("#password").value }),
    });
    const result = await response.json();
    if (!response.ok) {
      if (result.setup_required) { location.href = "/setup"; return; }
      throw new Error(result.message || "Login gagal.");
    }
    location.replace(result.redirect);
  } catch (error) {
    message.textContent = error.message;
    button.disabled = false;
  }
});
