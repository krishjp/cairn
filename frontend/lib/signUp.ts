import { apiRequest } from './api';

export const STILL_TO_SET = "Your account was made, but we couldn't save who can follow you. Please try again.";

/** An account that was made but whose choice isn't saved yet, kept because its sign-up token soon expires. */
let unfinished: { signupToken: string; token: string } | null = null;

/**
 * Makes the account, public or private as chosen. New accounts start public on the server, so the choice
 * is saved before the hiker is signed in. If that fails, calling this again finishes the same account.
 */
export async function signUp(signupToken: string, name: string, isPrivate: boolean): Promise<{ user: any; token: string }> {
  if (unfinished?.signupToken !== signupToken) {
    unfinished = null;
    const { user, token } = await apiRequest('/auth/email/signup', {
      method: 'POST',
      body: { signup_token: signupToken, display_name: name },
    });
    if (user.is_private === isPrivate) return { user, token };
    unfinished = { signupToken, token };
  }
  // Always sent on another try: the last one may have been saved even though its answer was lost
  const { token } = unfinished;
  try {
    const user = await apiRequest('/users/me', { method: 'PATCH', token, body: { is_private: isPrivate } });
    unfinished = null;
    return { user, token };
  } catch {
    throw new Error(STILL_TO_SET);
  }
}
