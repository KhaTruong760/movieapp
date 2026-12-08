import { useEffect, useRef } from 'react';

// Cloudflare Turnstile CAPTCHA widget.
//
// It loads Cloudflare's script once, draws the widget inside a <div>, and
// calls onVerify(token) when the visitor passes the check. The token must be
// sent to the backend, which confirms it with Cloudflare.
//
// Tokens can only be used once. To get a fresh one (for example after a
// failed registration), change the `resetKey` prop.

const SCRIPT_URL = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
const SITE_KEY = import.meta.env.VITE_TURNSTILE_SITE_KEY;

// Shared between all widgets so the script is only added to the page once.
let scriptLoadingPromise = null;

function loadTurnstileScript() {
  if (window.turnstile) {
    return Promise.resolve();
  }

  if (!scriptLoadingPromise) {
    scriptLoadingPromise = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = SCRIPT_URL;
      script.async = true;
      script.onload = () => resolve();
      script.onerror = () => {
        // Allow a later attempt to try again.
        scriptLoadingPromise = null;
        reject(new Error('Could not load the Turnstile script'));
      };
      document.head.appendChild(script);
    });
  }

  return scriptLoadingPromise;
}

function TurnstileWidget({ onVerify, onExpire, onError, resetKey }) {
  const containerRef = useRef(null);
  const widgetIdRef = useRef(null);

  // Keep the latest callbacks in refs, so the widget does not have to be
  // rebuilt every time the parent re-renders with new functions.
  const onVerifyRef = useRef(onVerify);
  const onExpireRef = useRef(onExpire);
  const onErrorRef = useRef(onError);
  onVerifyRef.current = onVerify;
  onExpireRef.current = onExpire;
  onErrorRef.current = onError;

  // Draw the widget when the component appears, remove it when it goes away.
  useEffect(() => {
    let isUnmounted = false;

    loadTurnstileScript()
      .then(() => {
        if (isUnmounted || !containerRef.current) {
          return;
        }
        widgetIdRef.current = window.turnstile.render(containerRef.current, {
          sitekey: SITE_KEY,
          theme: 'dark',
          callback: (token) => {
            if (onVerifyRef.current) {
              onVerifyRef.current(token);
            }
          },
          'expired-callback': () => {
            if (onExpireRef.current) {
              onExpireRef.current();
            }
          },
          'error-callback': () => {
            if (onErrorRef.current) {
              onErrorRef.current();
            }
          },
        });
      })
      .catch(() => {
        if (onErrorRef.current) {
          onErrorRef.current();
        }
      });

    return () => {
      isUnmounted = true;
      if (widgetIdRef.current !== null && window.turnstile) {
        window.turnstile.remove(widgetIdRef.current);
        widgetIdRef.current = null;
      }
    };
  }, []);

  // When resetKey changes, ask Cloudflare for a new token.
  useEffect(() => {
    if (widgetIdRef.current !== null && window.turnstile) {
      window.turnstile.reset(widgetIdRef.current);
    }
  }, [resetKey]);

  return <div ref={containerRef} className="flex justify-center" />;
}

export default TurnstileWidget;
