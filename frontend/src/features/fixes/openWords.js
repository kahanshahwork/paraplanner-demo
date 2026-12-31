/** The one way open questions are counted, on every screen. */
export const openWords = ({ matters = 0, questions = 0 } = {}) =>
  `${matters} matter${matters === 1 ? "" : "s"}, ${questions} question${questions === 1 ? "" : "s"} open`;
