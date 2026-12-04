// Read-aloud clips made by Gemini, kept in R2 so a passage is generated once.
// Keep the model, voice and limits in step with server/core/gemini_tts.py (the PC app).

export const TTS_MODEL = 'gemini-3.8-flash-lite-tts';
export const TTS_VOICE = 'Kore';
export const TTS_MAX_CHARS = 1500;

const SAMPLE_RATE = 24000;

/** 16-bit mono PCM behind a WAV header (some models answer with bare PCM). */
export function wavFromPcm(pcm, rate = SAMPLE_RATE) {
  const out = new Uint8Array(44 + pcm.length);
  const view = new DataView(out.buffer);
  const text = (at, s) => { for (let i = 0; i < s.length; i++) out[at + i] = s.charCodeAt(i); };
  text(0, 'RIFF'); view.setUint32(4, 36 + pcm.length, true); text(8, 'WAVE');
  text(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, 'data'); view.setUint32(40, pcm.length, true);
  out.set(pcm, 44);
  return out;
}

async function cacheKey(model, voice, text) {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${model}\n${voice}\n${text}`));
  return `tts/${[...new Uint8Array(hash)].map(b => b.toString(16).padStart(2, '0')).join('')}.wav`;
}

const failure = (status, error) => new Response(JSON.stringify({ error }), {
  status, headers: { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*' },
});

const audio = body => new Response(body, {
  headers: { 'Content-Type': 'audio/wav', 'Cache-Control': 'private, max-age=86400', 'Access-Control-Allow-Origin': '*' },
});

/** POST {text} -> audio/wav. The caller has already checked that the request may write. */
export async function handleTts(request, env, ctx, fetcher = fetch) {
  const data = await request.json().catch(() => ({}));
  const text = String(data.text || '').trim();
  if (!text) return failure(400, 'no text');
  if (text.length > TTS_MAX_CHARS) return failure(413, 'text too long');
  const key = await cacheKey(TTS_MODEL, TTS_VOICE, text);
  const kept = env.R2 ? await env.R2.get(key) : null;
  if (kept) return audio(kept.body);
  if (!env.GEMINI_API_KEY) return failure(503, 'GEMINI_API_KEY is not set on the server');
  const answer = await fetcher(`https://generativelanguage.googleapis.com/v1beta/models/${TTS_MODEL}:generateContent`, {
    method: 'POST',
    headers: { 'x-goog-api-key': env.GEMINI_API_KEY, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      contents: [{ parts: [{ text }] }],
      generationConfig: {
        responseModalities: ['AUDIO'],
        speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: TTS_VOICE } } },
      },
    }),
  });
  if (!answer.ok) return failure(answer.status === 429 ? 429 : 502, `Gemini answered ${answer.status}`);
  const part = (await answer.json())?.candidates?.[0]?.content?.parts?.[0]?.inlineData;
  if (!part?.data) return failure(502, 'Gemini sent no audio');
  const raw = Uint8Array.from(atob(part.data), c => c.charCodeAt(0));
  const wav = String(part.mimeType || '').includes('wav') ? raw : wavFromPcm(raw);
  if (env.R2) ctx?.waitUntil?.(env.R2.put(key, wav, { httpMetadata: { contentType: 'audio/wav' } }));
  return audio(wav);
}
