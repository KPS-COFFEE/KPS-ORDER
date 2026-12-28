/* Normalize a single pasted pin. Host, destination and coverage checks stay on the server. */
(() => {
  'use strict';
  window.enbishanPinLink = raw => {
    const clean = raw.replace(/[\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, '').trim();
    if ((clean.match(/https?:\/\//gi) || []).length !== 1) return clean;
    // Do not rewrite hosts, short link tokens, free-text searches or camera coordinates.
    const normalized = clean.replace(
      /([?&](?:q|query|destination)=-?\d+(?:\.\d+)?)(?:%20|[ +])*(?:,|%2[Cc]|،)(?:%20|[ +])*(-?\d+(?:\.\d+)?)(?=&|#|\s|$|[)؛،])/g,
      '$1,$2'
    );
    const match = normalized.match(/https:\/\/[^\s<>"']+/i);
    return match ? match[0].replace(/[)\]}>،,؛;.!؟]+$/g, '') : clean;
  };
})();
