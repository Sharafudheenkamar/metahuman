(() => {
  const form = document.getElementById('turn-form');
  const connectButton = document.getElementById('connect-stream');
  if (!connectButton) return;

  const disconnectButton = document.getElementById('disconnect-stream');
  const micButton = document.getElementById('toggle-mic');
  const status = document.getElementById('webrtc-status');
  const turnStatus = document.getElementById('turn-status');
  const video = document.getElementById('interviewer-stream');
  const hint = document.getElementById('media-mode-hint');
  const answer = document.getElementById('candidate-answer');
  const submit = document.getElementById('turn-submit');
  const stop = document.getElementById('turn-cancel');
  const liveTurn = document.getElementById('live-turn');
  const speechStatus = document.getElementById('speech-status');
  let socket = null;
  let peer = null;
  let microphone = null;
  let recognition = null;
  let recognitionRestartTimer = null;
  let recognitionFinalTimer = null;
  let recognizing = false;
  let remoteStream = null;
  let activeTurn = null;
  let controller = null;
  let canAnswer = false;
  let opening = false;
  let responseText = '';

  function setSpeechStatus(message) {
    if (speechStatus) speechStatus.textContent = message;
  }

  function submitRecognizedAnswer() {
    if (!answer || !answer.value.trim() || activeTurn || !canAnswer) return;
    if (form?.dataset.opening === '1') return;
    form.requestSubmit();
  }

  function setupSpeechRecognition() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setSpeechStatus('Live transcription is unavailable in this browser. Typed answers remain available.');
      return;
    }
    recognition = new SpeechRecognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = navigator.language || 'en-US';

    recognition.onstart = () => {
      recognizing = true;
      setSpeechStatus('Listening for your answer…');
    };

    recognition.onerror = (event) => {
      if (['aborted', 'no-speech'].includes(event.error)) return;
      setSpeechStatus(`Speech recognition error: ${event.error}`);
    };

    recognition.onend = () => {
      recognizing = false;
      if (microphone?.getAudioTracks()[0]?.enabled && peer?.connectionState === 'connected') {
        clearTimeout(recognitionRestartTimer);
        recognitionRestartTimer = setTimeout(() => {
          if (microphone?.getAudioTracks()[0]?.enabled) {
            try { recognition.start(); } catch (_) {}
          }
        }, 250);
      }
    };

    recognition.onresult = (event) => {
      let interim = '';
      let finalText = '';
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const text = event.results[index][0].transcript;
        if (event.results[index].isFinal) finalText += text;
        else interim += text;
      }

      if (activeTurn && (interim.trim() || finalText.trim())) {
        stopTurn();
      }

      if (finalText.trim()) {
        const separator = answer.value.trim() ? ' ' : '';
        answer.value = `${answer.value.trim()}${separator}${finalText.trim()}`;
        answer.dispatchEvent(new Event('input', {bubbles: true}));
        clearTimeout(recognitionFinalTimer);
        recognitionFinalTimer = setTimeout(submitRecognizedAnswer, 900);
        setSpeechStatus(`Transcript: ${answer.value}`);
      } else if (interim.trim()) {
        setSpeechStatus(`Hearing: ${interim.trim()}`);
      }
    };
  }

  const setTurnEnabled = (enabled) => {
    canAnswer = enabled;
    if (answer) answer.disabled = !enabled || opening;
    if (submit) submit.disabled = !enabled || Boolean(activeTurn);
    if (turnStatus && enabled && !activeTurn) turnStatus.textContent = 'Connected. You can begin your interview turn.';
  };

  function parseIceCandidates(sdp) {
    const candidates = [];
    let mediaIndex = -1;
    let mediaId = null;
    const cleaned = sdp.split(/\r?\n/).filter((line) => {
      if (line.startsWith('m=')) { mediaIndex += 1; mediaId = null; }
      if (line.startsWith('a=mid:')) mediaId = line.slice(6);
      if (line.startsWith('a=candidate:')) {
        candidates.push({candidate: line.slice(2), sdpMid: mediaId, sdpMLineIndex: mediaIndex});
        return false;
      }
      return line !== 'a=end-of-candidates';
    });
    return {sdp: `${cleaned.join('\r\n')}\r\n`, candidates};
  }

  function waitForIceGathering(pc) {
    if (pc.iceGatheringState === 'complete') return Promise.resolve();
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(resolve, 3000);
      const changed = () => {
        if (pc.iceGatheringState === 'complete') {
          clearTimeout(timeout);
          pc.removeEventListener('icegatheringstatechange', changed);
          resolve();
        }
      };
      pc.addEventListener('icegatheringstatechange', changed);
    });
  }

  function send(message) {
    if (!socket || socket.readyState !== 1) {
      throw new Error(`Signaling connection is not open (state ${socket?.readyState ?? 'missing'}).`);
    }
    socket.send(JSON.stringify(message));
  }

  async function waitForSignalingOpen() {
    for (let attempt = 0; attempt < 80; attempt += 1) {
      if (socket?.readyState === 1) return;
      await new Promise((resolve) => setTimeout(resolve, 25));
    }
    throw new Error('Timed out waiting for signaling WebSocket to open.');
  }

  async function handleSignal(message) {
    if (message.type === 'status') {
      status.textContent = `${message.status}: ${message.detail || ''}`;
      if (message.status === 'connected') {
        connectButton.disabled = true;
        disconnectButton.disabled = false;
        micButton.disabled = false;
        setTurnEnabled(true);
      } else if (['failed', 'closed', 'disconnected'].includes(message.status)) {
        setTurnEnabled(false);
      }
      return;
    }
    if (message.type === 'error') {
      status.textContent = `Connection error: ${message.message}`;
      return;
    }
    if (message.type !== 'answer') return;
    await peer.setRemoteDescription({type: message.sdpType, sdp: message.sdp});
    for (const candidate of (message.candidates || [])) await peer.addIceCandidate(candidate);
    await peer.addIceCandidate(null);
    if (message.videoMode === 'static_preview' && hint) {
      hint.textContent = 'WebRTC audio and microphone tracks are live. Video is a static preview; the GPU animation worker is not connected.';
    } else if (message.videoMode === 'prerecorded' && hint) {
      hint.textContent = 'Original prerecorded video and audio are streaming over WebRTC.';
    }
  }

  async function connect() {
    connectButton.disabled = true;
    status.textContent = 'Requesting microphone and opening signaling…';
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error('Microphone access requires HTTPS or localhost and a supported browser.');
      microphone = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true}});
      setupSpeechRecognition();
      peer = new RTCPeerConnection({iceServers: [{urls: 'stun:stun.l.google.com:19302'}]});
      remoteStream = new MediaStream();
      video.srcObject = remoteStream;
      peer.addTransceiver('audio', {direction: 'sendrecv'});
      peer.addTransceiver('video', {direction: 'recvonly'});
      const audioSender = peer.getSenders().find((sender) => sender.track?.kind === 'audio') || peer.getTransceivers().find((transceiver) => transceiver.receiver.track.kind === 'audio').sender;
      await audioSender.replaceTrack(microphone.getAudioTracks()[0]);
      peer.addEventListener('track', (event) => {
        remoteStream.addTrack(event.track);
        video.play().catch(() => { status.textContent = 'Stream connected. Press play on the video to start playback.'; });
      });
      peer.addEventListener('icecandidate', (event) => {
        if (!event.candidate) return;
        try {
          send({
            type: 'ice-candidate',
            candidate: {
              candidate: event.candidate.candidate,
              sdpMid: event.candidate.sdpMid,
              sdpMLineIndex: event.candidate.sdpMLineIndex,
            },
          });
        } catch (_) {}
      });
      peer.addEventListener('connectionstatechange', () => {
        if (peer) status.textContent = `WebRTC ${peer.connectionState}`;
        if (peer?.connectionState === 'connected') {
          disconnectButton.disabled = false;
          micButton.disabled = false;
          setTurnEnabled(true);
          if (recognition && !recognizing) {
            try { recognition.start(); } catch (_) {}
          }
        }
        if (peer?.connectionState === 'failed') disconnect();
      });
      const url = new URL(connectButton.dataset.signalUrl, window.location.href);
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
      socket = new WebSocket(url);
      await new Promise((resolve, reject) => {
        socket.addEventListener('open', resolve, {once: true});
        socket.addEventListener('error', () => reject(new Error('Could not open the signaling WebSocket.')), {once: true});
      });
      socket.addEventListener('message', (event) => {
        const message = JSON.parse(event.data);
        handleSignal(message).catch((error) => { status.textContent = error.message; });
      });
      socket.addEventListener('close', () => {
        if (peer && peer.connectionState !== 'closed') status.textContent = 'Signaling disconnected.';
        setTurnEnabled(false);
        connectButton.disabled = false;
        disconnectButton.disabled = true;
        micButton.disabled = true;
      });
      const offer = await peer.createOffer();
      await peer.setLocalDescription(offer);
      const prepared = parseIceCandidates(peer.localDescription.sdp);
      send({type: 'offer', sdpType: peer.localDescription.type, sdp: prepared.sdp, candidates: prepared.candidates});
      status.textContent = 'Offer sent. Establishing media tracks…';
    } catch (error) {
      status.textContent = `Connection error: ${error.message}`;
      await disconnect(true);
    }
  }

  async function disconnect(preserveStatus = false) {
    setTurnEnabled(false);
    clearTimeout(recognitionRestartTimer);
    clearTimeout(recognitionFinalTimer);
    if (recognition && recognizing) recognition.stop();
    recognition = null;
    recognizing = false;
    setSpeechStatus('Live transcription stopped.');
    if (activeTurn) await stopTurn();
    if (socket?.readyState === 1) {
      try { send({type: 'close'}); } catch (_) {}
      socket.close();
    }
    socket = null;
    if (peer) peer.close();
    peer = null;
    microphone?.getTracks().forEach((track) => track.stop());
    microphone = null;
    video.pause();
    video.srcObject = null;
    remoteStream = null;
    connectButton.disabled = false;
    disconnectButton.disabled = true;
    micButton.disabled = true;
    if (!preserveStatus) status.textContent = 'Disconnected';
  }

  async function stopTurn() {
    if (!activeTurn || !form) return;
    const turn = activeTurn;
    controller?.abort();
    try {
      await fetch(form.dataset.cancelUrl, {method: 'POST', headers: {'X-CSRFToken': form.dataset.csrf}, body: new URLSearchParams({turn_id: turn})});
    } catch (_) {}
    activeTurn = null;
    if (turnStatus) turnStatus.textContent = 'Response stopped.';
    if (stop) stop.disabled = true;
    if (submit) submit.disabled = !canAnswer;
  }

  if (form) {
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (!canAnswer || activeTurn) return;
      opening = form.dataset.opening === '1';
      const text = answer.value.trim();
      if (!opening && !text) { answer.focus(); return; }
      activeTurn = crypto.randomUUID();
      controller = new AbortController();
      if (submit) submit.disabled = true;
      if (stop) stop.disabled = false;
      if (turnStatus) turnStatus.textContent = 'Generating interviewer response…';
      responseText = '';
      if (liveTurn) liveTurn.textContent = opening ? 'Interviewer: ' : `Candidate: ${text}\nInterviewer: `;
      const body = new URLSearchParams({turn_id: activeTurn, opening: opening ? '1' : '0', candidate_answer: text});
      try {
        const response = await fetch(form.dataset.respondUrl, {method: 'POST', body, signal: controller.signal, headers: {'X-CSRFToken': form.dataset.csrf}});
        if (!response.ok || !response.body) throw new Error((await response.text()) || `Request failed (${response.status})`);
        if (opening) {
          form.dataset.opening = '0';
          answer.disabled = false;
          submit.textContent = 'Send answer';
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        while (true) {
          const {value, done} = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, {stream: true});
          let split;
          while ((split = buffer.indexOf('\n\n')) !== -1) {
            const frame = buffer.slice(0, split);
            buffer = buffer.slice(split + 2);
            let type = 'message';
            let data = '';
            for (const line of frame.split('\n')) {
              if (line.startsWith('event:')) type = line.slice(6).trim();
              if (line.startsWith('data:')) data += line.slice(5).trim();
            }
            if (!data) continue;
            const payload = JSON.parse(data);
            if (type === 'status' && turnStatus) turnStatus.textContent = payload.message;
            else if (type === 'text') {
              responseText += payload.text;
              if (turnStatus) turnStatus.textContent = 'Interviewer is responding over WebRTC…';
              if (liveTurn) liveTurn.textContent = `${opening ? '' : `Candidate: ${text}\n`}Interviewer: ${responseText}`;
            } else if (type === 'audio' && turnStatus) turnStatus.textContent = 'Interviewer speech is being sent over the WebRTC audio track…';
            else if (type === 'error' && turnStatus) turnStatus.textContent = payload.message;
            else if (type === 'done' && turnStatus) turnStatus.textContent = payload.cancelled ? 'Response stopped.' : 'Your turn.';
          }
        }
        if (!opening) answer.value = '';
      } catch (error) {
        if (error.name !== 'AbortError' && turnStatus) turnStatus.textContent = error.message;
      } finally {
        activeTurn = null;
        if (stop) stop.disabled = true;
        if (submit) submit.disabled = !canAnswer;
      }
    });
    stop?.addEventListener('click', stopTurn);
    setTurnEnabled(false);
  }
  connectButton.addEventListener('click', connect);
  disconnectButton.addEventListener('click', disconnect);
  micButton.addEventListener('click', () => {
    const track = microphone?.getAudioTracks()[0];
    if (!track) return;
    track.enabled = !track.enabled;
    micButton.textContent = track.enabled ? 'Mute microphone' : 'Unmute microphone';
    micButton.classList.toggle('muted', !track.enabled);
    if (track.enabled) {
      if (recognition && !recognizing) {
        try { recognition.start(); } catch (_) {}
      }
    } else if (recognition && recognizing) {
      recognition.stop();
      setSpeechStatus('Microphone muted.');
    }
  });
  window.addEventListener('beforeunload', () => {
    microphone?.getTracks().forEach((track) => track.stop());
    peer?.close();
    socket?.close();
  });
})();
