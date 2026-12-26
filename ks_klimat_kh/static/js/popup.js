document.addEventListener("DOMContentLoaded", () => {
    const showPopupButton = document.getElementById("show-popup-button");
    const extraPopupButtons = document.querySelectorAll("[data-open-order]");
    const popupContainer = document.getElementById("popup-container");
    const closePopupButton = document.getElementById("close-popup-button");
    let popupTrigger = null;

    if (!showPopupButton || !popupContainer || !closePopupButton) {
        return;
    }

    function getFocusableElements() {
        return Array.from(
            popupContainer.querySelectorAll(
                'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
            )
        ).filter((element) => element.getClientRects().length > 0);
    }

    function openPopup(trigger = null) {
        if (trigger instanceof HTMLElement) {
            popupTrigger = trigger;
        }
        popupContainer.classList.add("is-open");
        popupContainer.setAttribute("aria-hidden", "false");
        const target = popupContainer.querySelector(".form-errors[tabindex], .input-field:invalid, .input-field");
        (target || closePopupButton).focus();
    }

    function closePopup() {
        popupContainer.classList.remove("is-open");
        popupContainer.setAttribute("aria-hidden", "true");
        if (popupTrigger && document.contains(popupTrigger)) {
            popupTrigger.focus();
        }
    }

    showPopupButton.addEventListener("click", () => openPopup(showPopupButton));
    extraPopupButtons.forEach((button) => {
        button.addEventListener("click", (event) => {
            event.preventDefault();
            openPopup(button);
        });
    });
    closePopupButton.addEventListener("click", closePopup);
    popupContainer.addEventListener("click", (event) => {
        if (event.target === popupContainer) {
            closePopup();
        }
    });
    document.addEventListener("keydown", (event) => {
        if (!popupContainer.classList.contains("is-open")) {
            return;
        }

        if (event.key === "Escape") {
            closePopup();
            return;
        }

        if (event.key === "Tab") {
            const focusableElements = getFocusableElements();
            if (!focusableElements.length) {
                event.preventDefault();
                return;
            }

            const firstElement = focusableElements[0];
            const lastElement = focusableElements[focusableElements.length - 1];
            if (event.shiftKey && document.activeElement === firstElement) {
                event.preventDefault();
                lastElement.focus();
            } else if (!event.shiftKey && document.activeElement === lastElement) {
                event.preventDefault();
                firstElement.focus();
            }
        }
    });
    const orderForm = popupContainer.querySelector("form");
    const submitButton = orderForm && orderForm.querySelector('button[type="submit"]');
    if (submitButton) {
        orderForm.addEventListener("submit", () => {
            submitButton.disabled = true;
        });
        // A page restored from the back/forward cache keeps the disabled state.
        window.addEventListener("pageshow", () => {
            submitButton.disabled = false;
        });
    }
    if (popupContainer.classList.contains("is-open")) {
        openPopup();
    } else {
        popupContainer.setAttribute("aria-hidden", "true");
    }
});
