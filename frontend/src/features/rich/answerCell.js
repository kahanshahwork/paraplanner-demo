/* The mark that stands for "leave this cell empty, for the adviser to write in".
 *
 * The query pack is sent to the adviser as a Word file with a shaded, empty
 * "Adviser's answer" cell beside every query. A markdown table cannot express an
 * empty cell with room to type, so the cell carries this marker and the Word
 * builder turns it into a taller, shaded, EMPTY cell. The marker never reaches
 * the file as text — if it did, it would be read back as an answer. */
export const ANSWER_CELL = "@@ANSWER@@";
