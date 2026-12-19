(function () {
  var el = document.querySelector('[data-countdown]');
  if (!el) return;
  var target = new Date(el.getAttribute('data-countdown')).getTime();
  var days = el.querySelector('[data-days]');
  var hours = el.querySelector('[data-hours]');
  function tick() {
    // H05: never show negative values once the target time is reached.
    var diff = Math.max(0, target - Date.now());
    days.textContent = Math.floor(diff / 86400000);
    hours.textContent = Math.floor((diff % 86400000) / 3600000);
  }
  tick();
  setInterval(tick, 60000);
})();
