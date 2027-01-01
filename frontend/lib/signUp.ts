import { apiRequest } from './api';

export const STILL_TO_SET = "Your account was made, but we couldn't save who can follow you. Please try again.";

/**
 * Makes the account, public or private as chosen. New accounts start public on the server, so the choice
 * is saved before the hiker is signed in. If that fails, calling this again finishes the same account.
 */
export async function signUp(signupToken: string, name: string, isPrivate: boolean): Promise<{ user: any; token: string }> {
  const { user, token } = await apiRequest('/auth/email/signup', {
    method: 'POST',
    body: { signup_token: signupToken, display_name: name },
  });
  if (user.is_private === isPrivate) return { user, token };
  try {
    return { user: await apiRequest('/users/me', { method: 'PATCH', token, body: { is_private: isPrivate } }), token };
  } catch {
    throw new Error(STILL_TO_SET);
  }
}
