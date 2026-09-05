document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("nav-toggle");
    const menu = document.getElementById("primary-nav-menu");

    if (!toggle || !menu) {
        return;
    }

    function isOpen() {
        return menu.classList.contains("is-open");
    }

    function closeMenu({ returnFocus = false } = {}) {
        menu.classList.remove("is-open");
        toggle.setAttribute("aria-expanded", "false");
        if (returnFocus) {
            toggle.focus();
        }
    }

    function openMenu() {
        menu.classList.add("is-open");
        toggle.setAttribute("aria-expanded", "true");
    }

    toggle.addEventListener("click", () => {
        if (isOpen()) {
            closeMenu();
        } else {
            openMenu();
        }
    });

    menu.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && isOpen()) {
            closeMenu({ returnFocus: true });
        }
    });

    document.addEventListener("click", (event) => {
        if (!isOpen()) {
            return;
        }
        if (event.target === toggle || toggle.contains(event.target) || menu.contains(event.target)) {
            return;
        }
        closeMenu();
    });

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && isOpen()) {
            closeMenu({ returnFocus: true });
        }
    });
});
