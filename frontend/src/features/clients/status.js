/** "1 case", "2 cases". */
export const count = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
