// F03/F10: several files at once, one request per file with its own progress, error and retry.
(function () {
  var form = document.getElementById("upload-form");
  if (!form) return;
  var list = document.getElementById("upload-list");
  var t = JSON.parse(document.getElementById("upload-texts").textContent);
  var csrf = form.querySelector("[name=csrfmiddlewaretoken]").value;
  var MAX_PHOTO = 20 * 1024 * 1024, MAX_VIDEO = 200 * 1024 * 1024;
  var queue = [], busy = 0;

  function isVideo(f) { return /\.(mp4|mov|m4v)$/i.test(f.name) || /^video\//.test(f.type); }

  function row(file) {
    var li = document.createElement("li");
    var name = document.createElement("div"); name.textContent = file.name;
    var bar = document.createElement("progress"); bar.max = 100; bar.value = 0;
    var msg = document.createElement("div");
    li.appendChild(name); li.appendChild(bar); li.appendChild(msg);
    list.appendChild(li);
    return { li: li, bar: bar, msg: msg };
  }

  function fail(job, text) {
    job.ui.msg.className = "err";
    job.ui.msg.textContent = t.fail + ": " + text + " ";
    var b = document.createElement("button");
    b.type = "button"; b.className = "btn secondary"; b.textContent = t.retry;
    b.onclick = function () { job.ui.msg.textContent = ""; queue.push(job); pump(); };
    job.ui.msg.appendChild(b);
  }

  function send(job) {
    busy++;
    var fd = new FormData();
    fd.append("file", job.file);
    fd.append("event_day", job.day);
    var xhr = new XMLHttpRequest();
    xhr.open("POST", form.dataset.url);
    xhr.setRequestHeader("X-CSRFToken", csrf);
    xhr.upload.onprogress = function (e) { if (e.lengthComputable) job.ui.bar.value = Math.round(e.loaded / e.total * 95); };
    xhr.onload = function () {
      busy--;
      var data = {};
      try { data = JSON.parse(xhr.responseText); } catch (e) { data = { ok: false, error: xhr.status === 413 ? t.toolarge : xhr.statusText }; }
      if (data.ok) {
        job.ui.bar.value = 100;
        job.ui.msg.className = "ok";
        job.ui.msg.textContent = (data.duplicate ? t.dup : t.done) + " · " + data.event_day;
      } else { job.ui.bar.value = 0; fail(job, data.error || "?"); }
      pump();
    };
    xhr.onerror = function () { busy--; job.ui.bar.value = 0; fail(job, t.net); pump(); };
    xhr.send(fd);
  }

  function pump() { while (busy < 2 && queue.length) send(queue.shift()); }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var input = document.getElementById("files");
    var day = document.getElementById("event_day").value;
    Array.prototype.forEach.call(input.files, function (file) {
      var job = { file: file, day: day, ui: row(file) };
      var limit = isVideo(file) ? MAX_VIDEO : MAX_PHOTO;
      if (file.size > limit) { fail(job, t.toolarge); return; }
      queue.push(job);
    });
    input.value = "";
    pump();
  });
})();
