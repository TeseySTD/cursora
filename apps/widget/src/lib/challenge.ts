import {
  challengesAnswerChallenge,
  challengesIssueChallenge,
  type AnswerResponse,
  type ChallengeResponse,
  type TrajectoryPoint,
} from "@cursora/api-client";

/**
 * The challenge can no longer be answered (409): it expired, was replaced by a newer one, or the
 * session left `challenge_required`. A new challenge may still be issued.
 */
export class ChallengeGoneError extends Error {
  constructor() {
    super("the challenge can no longer be answered");
    this.name = "ChallengeGoneError";
  }
}

function failure(action: string, response: unknown): Error {
  // Undefined when the request never got an answer (network error).
  const status = (response as Response | undefined)?.status;
  return new Error(`could not ${action} (${status ?? "network error"})`);
}

/**
 * Asks for a new route for the session in the cookie; any earlier pending route fails.
 *
 * Throws on any answer but 2xx (401: no live session, 409: the session is not
 * `challenge_required`) and on network errors.
 */
export async function issueChallenge(apiBaseUrl: string): Promise<ChallengeResponse> {
  const { data, response } = await challengesIssueChallenge({
    baseUrl: apiBaseUrl,
    credentials: "include",
  });
  if (data) return data;
  throw failure("issue a challenge", response);
}

/**
 * Sends the visitor's drag along the route of challenge `id`. The server checks it and returns
 * the decision; the drag also reaches the Risk Engine as pointer movement.
 *
 * Throws `ChallengeGoneError` on 409 and a plain error on any other failure.
 */
export async function answerChallenge(
  apiBaseUrl: string,
  id: number,
  trajectory: TrajectoryPoint[],
): Promise<AnswerResponse> {
  const { data, response } = await challengesAnswerChallenge({
    baseUrl: apiBaseUrl,
    path: { challenge_id: id },
    body: { trajectory },
    credentials: "include",
  });
  if (data) return data;
  if ((response as Response | undefined)?.status === 409) throw new ChallengeGoneError();
  throw failure("answer the challenge", response);
}
