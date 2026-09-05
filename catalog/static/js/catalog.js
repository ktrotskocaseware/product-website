document.addEventListener("DOMContentLoaded", () => {
    const cards = document.querySelectorAll(".conditioner-item");

    cards.forEach((card) => {
        card.addEventListener("click", (event) => {
            if (event.target.closest("input, button, label, a, form")) {
                return;
            }

            const href = card.dataset.href;
            if (href) {
                window.location.href = href;
                return;
            }

            console.error("Missing data-href attribute for the clicked element.");
        });
    });
});
