/**
 * Firebase client init.
 *
 * These keys (apiKey, authDomain, etc.) are NOT secrets -- Firebase client
 * config is public by design (it is always visible in the browser, e.g. via
 * "view source" on any site). Real security comes from the Firebase
 * Console's "Authorized domains" plus the backend's `verify_firebase_token`
 * (which cryptographically verifies the ID token), not from hiding config.
 * That is why keeping these values in `.env` with the VITE_ prefix
 * (frontend build-time env vars) is safe.
 */
import { initializeApp } from 'firebase/app'
import { GoogleAuthProvider, getAuth } from 'firebase/auth'

const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY,
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN,
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID,
  appId: import.meta.env.VITE_FIREBASE_APP_ID,
}

export const firebaseApp = initializeApp(firebaseConfig)
export const auth = getAuth(firebaseApp)
export const googleProvider = new GoogleAuthProvider()
