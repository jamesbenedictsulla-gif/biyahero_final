/* Live map for passengers and the admin. Asks the server every 2 seconds. */
(() => {
  const root = document.getElementById("live");
  const isAdmin = root.dataset.admin === "1";
  const token = document.querySelector('meta[name="csrf-token"]').content;
  const $ = (id) => document.getElementById(id);
  const POLL_MS = 2000;

  const map = L.map("map").setView([8.95, 125.54], 10);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    referrerPolicy: "strict-origin-when-cross-origin",
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map);

  const stopLayer = L.layerGroup().addTo(map);
  const routeLine = L.polyline([], { color: "#069b01", weight: 5, opacity: 0.7 }).addTo(map);
  const markers = new Map();           // bus_id -> marker
  let data = { stops: [], buses: [] };
  let selected = root.dataset.selected.toUpperCase();
  let drawnRoute = "";
  let fitted = "";
  let dragging = false;

  /* Text only: names come from users, so they are never treated as HTML. */
  function element(tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  const current = () => data.buses.find((b) => b.bus_id === selected);
  const stopById = (id) => data.stops.find((s) => s.stop_id === id);

  function minutes(seconds) {
    const m = Math.max(1, Math.round(seconds / 60));
    return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
  }

  function describe(bus) {
    const trip = bus.trip;
    if (!trip) return "No active trip";
    const stops = bus.stop_ids.map(stopById);
    if (trip.status === "arrived") return `Arrived at ${stops[trip.current_index].name}`;
    if (trip.status === "stopped") {
      return `Stopped at ${stops[trip.current_index].name}, leaves in ${minutes(trip.departs_in)}`;
    }
    return `On the way to ${stops[trip.next_index].name}, arriving in ${minutes(trip.etas[trip.next_index])}`;
  }

  function drawStops(bus) {
    const route = bus ? bus.stop_ids : [];
    const key = JSON.stringify([selected, route, data.stops]);
    if (key === drawnRoute) return;        // keeps open popups open
    drawnRoute = key;
    stopLayer.clearLayers();
    for (const stop of data.stops) {
      const order = route.indexOf(stop.stop_id);
      const size = order >= 0 ? 28 : 16;
      const icon = L.divIcon({
        className: "",
        iconSize: [size, size],
        html: element("div", order >= 0 ? String(order + 1) : "", order >= 0 ? "stop-pin" : "stop-pin off"),
      });
      icon.options.html.style.cssText = `width:${size}px;height:${size}px`;
      const label = order >= 0 ? `Stop ${order + 1}: ${stop.name}` : stop.name;
      L.marker([stop.latitude, stop.longitude], { icon, title: label })
        .bindPopup(element("strong", label))
        .bindTooltip(element("span", stop.name), { direction: "top", offset: [0, -size / 2] })
        .addTo(stopLayer);
    }
    const line = route.map(stopById).map((s) => [s.latitude, s.longitude]);
    routeLine.setLatLngs(line);
    if (fitted !== selected) {
      const points = line.length ? line : data.stops.map((s) => [s.latitude, s.longitude]);
      if (bus) points.push([bus.latitude, bus.longitude]);
      if (points.length) map.fitBounds(points, { padding: [45, 45] });
      fitted = selected;
    }
  }

  function busIcon(bus) {
    const pin = element("div", bus.bus_id, bus.bus_id === selected ? "bus-pin selected" : "bus-pin");
    pin.style.cssText = "width:58px;height:28px";
    // anchored just below the point, so it does not hide the stop number
    return L.divIcon({ className: "", iconSize: [58, 28], iconAnchor: [29, -10], html: pin });
  }

  function drawBuses() {
    for (const [id, marker] of markers) {
      if (!data.buses.some((b) => b.bus_id === id)) {
        marker.remove();
        markers.delete(id);
      }
    }
    for (const bus of data.buses) {
      const position = [bus.latitude, bus.longitude];
      const canDrag = isAdmin && !bus.trip;
      const look = `${bus.bus_id === selected}|${canDrag}`;
      let marker = markers.get(bus.bus_id);
      if (marker && marker.look !== look) {
        marker.remove();
        marker = null;
      }
      if (!marker) {
        marker = L.marker(position, { icon: busIcon(bus), draggable: canDrag, zIndexOffset: 1000 }).addTo(map);
        marker.look = look;
        marker.on("click", () => choose(bus.bus_id));
        marker.on("dragstart", () => { dragging = true; });
        marker.on("dragend", async () => {
          const spot = marker.getLatLng().wrap();
          await send(bus.bus_id, "move", { latitude: spot.lat, longitude: spot.lng });
          dragging = false;
          refresh();
        });
        markers.set(bus.bus_id, marker);
      } else {
        marker.setLatLng(position);
      }
    }
  }

  function drawPanel() {
    const select = $("bus-select");
    const options = data.buses.map((b) => `${b.bus_id}:${b.name}`).join("|");
    if (select.dataset.options !== options) {
      select.replaceChildren(...data.buses.map((b) => new Option(`${b.name} [${b.bus_id}]`, b.bus_id)));
      select.dataset.options = options;
    }
    const bus = current();
    select.value = selected;
    $("route-text").textContent = bus ? bus.route : "No buses yet.";
    $("seat-text").textContent = bus ? `${bus.seats_left} / ${bus.capacity} seats left` : "";
    $("seat-text").classList.toggle("full", Boolean(bus) && bus.seats_left === 0);
    $("status-text").textContent = bus ? describe(bus) : "";
    $("book-link").hidden = !bus || bus.seats_left === 0;
    if (bus) $("book-link").href = `/book/${encodeURIComponent(bus.bus_id)}`;
    if (isAdmin) {
      $("start").disabled = !bus || bus.stop_ids.length < 2;
      $("start").textContent = bus && bus.trip ? "Restart trip" : "Start trip";
      $("end").disabled = !bus || !bus.trip;
    }

    const items = (bus ? bus.stop_ids : []).map((id, index) => {
      const trip = bus.trip;
      let state = "";
      let note = index === 0 ? "Start" : index === bus.stop_ids.length - 1 ? "End" : "Stop point";
      if (trip) {
        const here = trip.status !== "driving" && trip.current_index === index;
        if (here) {
          state = "here";
          note = "Bus is here";
        } else if (index <= trip.current_index) {
          state = "done";
          note = "Passed";
        } else {
          state = index === trip.next_index ? "next" : "";
          note = `Arrives in ${minutes(trip.etas[index])}`;
        }
      }
      const item = element("li", "", state);
      const text = element("div", stopById(id).name);
      text.append(element("small", note));
      item.append(element("b", String(index + 1)), text);
      item.style.cursor = "pointer";
      item.addEventListener("click", () => {
        const stop = stopById(id);
        map.setView([stop.latitude, stop.longitude], 14);
      });
      return item;
    });
    // only redraw when something changed
    const signature = items.map((i) => i.className + i.textContent).join("|") + selected;
    if ($("timeline").dataset.signature !== signature) {
      $("timeline").replaceChildren(...items);
      $("timeline").dataset.signature = signature;
    }
  }

  function render() {
    if (!current()) selected = data.buses.length ? data.buses[0].bus_id : "";
    drawStops(current());
    drawBuses();
    drawPanel();
  }

  function choose(id) {
    selected = id;
    render();
  }

  function showError(text) {
    $("map-error").textContent = text;
    $("map-error").hidden = !text;
  }

  async function refresh() {
    if (dragging) return;
    try {
      const response = await fetch("/api/live", { cache: "no-store" });
      if (!response.ok) throw new Error();
      const fresh = await response.json();
      if (dragging) return;
      data = fresh;
      render();
      $("updated").textContent = `Updated ${new Date().toLocaleTimeString()}`;
    } catch (error) {
      $("updated").textContent = "Connection lost, retrying...";
    }
  }

  async function send(busId, action, body = {}) {
    showError("");
    try {
      const response = await fetch(`/api/admin/buses/${encodeURIComponent(busId)}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        const reply = await response.json().catch(() => ({}));
        showError(reply.error || "That did not work. Reload the page and try again.");
      }
    } catch (error) {
      showError("Cannot reach the server.");
    }
  }

  $("bus-select").addEventListener("change", (event) => choose(event.target.value));
  if (isAdmin) {
    $("start").addEventListener("click", async () => {
      await send(selected, "start", { speed: $("speed").value });
      refresh();
    });
    $("end").addEventListener("click", async () => {
      await send(selected, "end");
      refresh();
    });
  }

  async function loop() {
    await refresh();
    setTimeout(loop, POLL_MS);
  }
  loop();
})();
