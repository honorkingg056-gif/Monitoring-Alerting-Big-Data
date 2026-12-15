const form = document.querySelector("#setup-form");
const message = document.querySelector("#form-message");
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(form));
  if (values.admin_username.trim().toLowerCase() === values.monitor_username.trim().toLowerCase()) {
    message.textContent = "Username Admin dan Monitoring harus berbeda.";
    return;
  }
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  message.className = "form-message";
  message.textContent = "Menyimpan akun ke PostgreSQL…";
  try {
    const response = await fetch("/api/auth/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(values),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || "Setup akun gagal.");
    message.className = "form-message success";
    message.textContent = result.message;
    form.reset();
    setTimeout(() => location.replace("/login"), 900);
  } catch (error) {
    message.textContent = error.message;
    button.disabled = false;
  }
});
