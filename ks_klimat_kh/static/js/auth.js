document.querySelectorAll("[data-toggle-password]").forEach((toggle) => {
    const input = document.getElementById(toggle.dataset.togglePassword);
    if (input) {
        toggle.addEventListener("change", () => {
            input.type = toggle.checked ? "text" : "password";
        });
    }
});
