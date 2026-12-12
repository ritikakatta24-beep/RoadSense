(function () {
  // Copy the button and file picker. The copies do not have the old fake actions.
  const oldBtn = document.getElementById('btn-upload-trigger');
  const oldInput = document.getElementById('video-file-input');
  const btn = oldBtn.cloneNode(true);
  const input = oldInput.cloneNode(true);
  oldBtn.replaceWith(btn);
  oldInput.replaceWith(input);

  const bar = document.getElementById('upload-progress-bar');
  const text = document.getElementById('upload-status-text');
  const fill = document.getElementById('upload-progress-fill');

  // Show a message and set the bar width
  function show(message, percent) {
    bar.classList.remove('hidden');
    text.textContent = message;
    fill.style.width = percent + '%';
  }

  const wait = ms => new Promise(done => setTimeout(done, ms));

  btn.addEventListener('click', () => input.click());

  input.addEventListener('change', async () => {
    const file = input.files[0];
    if (!file) return;
    btn.disabled = true;
    const start = Date.now();

    try {
      // Send the video to the backend
      show('Uploading ' + file.name + '...', 10);
      const form = new FormData();
      form.append('file', file);
      const res = await fetch('/api/upload', { method: 'POST', body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Upload failed');

      // Ask for the status every 2 seconds
      while (true) {
        const s = await (await fetch('/api/status/' + data.job)).json();
        if (s.stage === 'error') throw new Error(String(s.error).slice(0, 200));
        if (s.stage === 'done') break;

        const passed = Math.round((Date.now() - start) / 1000);
        const percent = { queued: 20, preparing: 40, detecting: 70 }[s.stage] || 20;
        const guess = s.eta ? ', estimate about ' + s.eta + ' s' : '';
        show('Stage: ' + s.stage + ' (' + passed + ' s passed' + guess + ')', percent);
        await wait(2000);
      }

      // Remember this job and reload, so the page shows its results
      show('Done. Loading results...', 100);
      document.cookie = 'rs_job=' + data.job + '; path=/';
      location.href = '/';
    } catch (err) {
      show('Could not analyse: ' + err.message, 0);
      btn.disabled = false;
      input.value = '';
    }
  });
})();
