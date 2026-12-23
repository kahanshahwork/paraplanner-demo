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
  const doc = kind === "roa" ? "Record of Advice" : "Statement of Advice";
  const signature = (name) => [`**${name || "Client name"}:** ${name ? "" : BLANK}`, `Signature: ${BLANK}`, `Date: ${BLANK}`];
  return [
    "# Authority to Proceed",
    "This section contains important information. Please read the declaration below carefully before signing.",
    "Select one:",
    `☐ ${my[0].toUpperCase() + my.slice(1)} details in this ${doc} are correct. ${I} ${have} received Product Disclosure Statements for all products recommended in it (where applicable). ${I} wish to proceed with the advice set out in it.`,
    `☐ ${I} ${have} chosen to make the following variations to the advice. ${I} understand that by varying the advice ${I} risk making a financial decision that may not be appropriate for ${my} circumstances.`,
    BLANK, BLANK, BLANK,
    `- ${I} understand that the advice may not be appropriate for ${my} circumstances and goals if the details ${I} provided are incomplete or incorrect.`,
    `- ${I} understand that the value of recommended investments may rise and fall with market conditions and that no future performance is guaranteed.`,
    `- ${I} ${have} received and understood the ${licensee || "licensee's"} Financial Services Guide, including the Adviser Profile.`,
    `- Where applicable, ${I} authorise the collection, storage and supply of ${my} personal information, including ${my} Tax File Number, in accordance with the Australian Privacy Principles.`,
    ...(names.length ? names : [""]).flatMap(signature),
    `**Adviser:** ${adviser || BLANK}`, `Authorised representative number: ${BLANK}`, `Signature: ${BLANK}`, `Date: ${BLANK}`,
  ].join("\n\n");
}

export const withAuthority = (document, details) =>
  (INCLUDE_AUTHORITY ? `${document.trimEnd()}\n\n${authorityToProceed(details)}\n` : document);
