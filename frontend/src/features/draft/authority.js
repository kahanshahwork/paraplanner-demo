/**
 * The authority to proceed, added to the Word file from the case's own details. The
 * writer never produces or changes it, because a client signs it. Anything not held is
 * left as a blank line to fill in. Set INCLUDE_AUTHORITY to false to leave it out.
 */
export const INCLUDE_AUTHORITY = true;
const BLANK = "______________________________";

export function authorityToProceed({ kind, client = "", adviser = "", licensee = "" }) {
  const names = client.split(/\s+(?:and|&)\s+/).map((n) => n.trim()).filter(Boolean);
  const [I, my, have] = names.length > 1 ? ["We", "our", "have"] : ["I", "my", "have"];
  const i = I === "We" ? "we" : "I";                       // inside a sentence
  const doc = kind === "roa" ? "Record of Advice" : "Statement of Advice";
  // A name is printed only where the record holds it whole. "A and B Surname" holds
  // neither person's full name, so each signer then writes their own.
  const whole = names.every((n) => n.includes(" "));
  const signers = names.length ? names.map((n) => (whole ? n : "")) : [""];
  const signature = (name) => [name ? `**${name}:**` : `Client name: ${BLANK}`, `Signature: ${BLANK}`, `Date: ${BLANK}`];
  return [
    "# Authority to Proceed",
    "This section contains important information. Please read the declaration below carefully before signing.",
    "Select one:",
    `☐ The details about ${names.length > 1 ? "us" : "me"} in this ${doc} are right. Where a product is recommended, ${i} ${have} been given its disclosure statement. ${I} want to go ahead with the advice.`,
    `☐ ${I} want to change the advice as written below. ${I} understand that advice changed this way may not suit ${my} circumstances.`,
    BLANK, BLANK, BLANK,
    `- ${I} understand that if what ${i} told you is missing something or is wrong, the advice may not suit ${names.length > 1 ? "us" : "me"}.`,
    `- ${I} understand that investments can lose value as well as gain it, and that no return is promised.`,
    `- ${I} ${have} been given the ${licensee || "licensee's"} Financial Services Guide and adviser profile, and ${i} ${have} read them.`,
    `- Where it is needed, ${i} agree to ${my} personal information, including ${my} tax file number, being collected, kept and passed on as the privacy law allows.`,
    ...signers.flatMap(signature),
    `**Adviser:** ${adviser || BLANK}`, `Authorised representative number: ${BLANK}`, `Signature: ${BLANK}`, `Date: ${BLANK}`,
  ].join("\n\n");
}

export const withAuthority = (document, details) =>
  (INCLUDE_AUTHORITY ? `${document.trimEnd()}\n\n${authorityToProceed(details)}\n` : document);
