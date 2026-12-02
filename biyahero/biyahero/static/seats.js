/* Seat picker: shows the selection and keeps taken seats up to date. */
(() => {
  const form = document.getElementById("seat-form");
  const max = Number(form.dataset.max);
  const boxes = [...form.querySelectorAll('input[name="seats"]')];
  const picked = document.getElementById("picked");
  const button = document.getElementById("confirm");
  const notice = document.getElementById("seat-notice");

  const selected = () => boxes.filter((b) => b.checked).map((b) => b.value);

  function say(text) {
    notice.textContent = text;
    notice.hidden = !text;
  }

  function show() {
    const seats = selected();
    picked.textContent = seats.length ? "seat " + seats.join(", ") : "none";
    button.disabled = seats.length === 0;
  }

  form.addEventListener("change", (event) => {
    say("");
    if (selected().length > max) {
      event.target.checked = false;
      say(`You can book up to ${max} seats at a time.`);
    }
    show();
  });

  async function refresh() {
    try {
      const response = await fetch(form.dataset.url, { cache: "no-store" });
      if (!response.ok || response.redirected) return;
      const data = await response.json();
      const lost = [];
      for (const box of boxes) {
        const number = Number(box.value);
        const mine = data.mine.includes(number);
        const taken = data.taken.includes(number);
        if (taken && box.checked) {
          box.checked = false;
          lost.push(number);
        }
        box.disabled = taken;
        const seat = box.parentElement;
        seat.classList.toggle("mine", mine);
        seat.classList.toggle("taken", taken && !mine);
        seat.title = data.names[number] ? `Seat ${number}: ${data.names[number]}` : `Seat ${number}`;
      }
      const left = document.getElementById("seats-left");
      left.textContent = `${data.seats_left} / ${data.capacity} seats left`;
      left.classList.toggle("full", data.seats_left === 0);
      if (lost.length) say(`Seat ${lost.join(", ")} was just taken. Please choose another.`);
      show();
    } catch (error) {
      /* offline for a moment: try again on the next tick */
    }
  }

  show();
  setInterval(refresh, 3000);
})();
