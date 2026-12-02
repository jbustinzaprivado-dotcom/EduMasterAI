/** Página Evaluaciones (D63): agrupa las evaluaciones por oferta (curso · cohorte) y las ordena por fecha límite. */

export interface GroupableAssessment {
  offering_id: string;
  course_title: string;
  cohort: string;
  due_at: string;
  submissions: number | null;
  graded: number | null;
  mine: { attempts: number; best_score: number | null } | null;
  can_manage: boolean;
}

export interface AssessmentGroup<T extends GroupableAssessment> {
  offeringId: string;
  courseTitle: string;
  cohort: string;
  items: T[];
  /** Estudiante: evaluaciones aún abiertas sin entregar. */
  pending: number;
  /** Docente: entregas sin calificar en las evaluaciones que gestiona. */
  toGrade: number;
}

export function groupByOffering<T extends GroupableAssessment>(list: T[], now: Date = new Date()): AssessmentGroup<T>[] {
  const map = new Map<string, AssessmentGroup<T>>();
  for (const a of list) {
    let g = map.get(a.offering_id);
    if (!g) {
      g = { offeringId: a.offering_id, courseTitle: a.course_title, cohort: a.cohort, items: [], pending: 0, toGrade: 0 };
      map.set(a.offering_id, g);
    }
    g.items.push(a);
    if (a.mine && a.mine.attempts === 0 && new Date(a.due_at) >= now) g.pending += 1;
    if (a.can_manage) g.toGrade += Math.max(0, (a.submissions ?? 0) - (a.graded ?? 0));
  }
  const groups = [...map.values()];
  for (const g of groups) g.items.sort((x, y) => x.due_at.localeCompare(y.due_at));
  return groups.sort((x, y) => x.courseTitle.localeCompare(y.courseTitle, "es") || x.cohort.localeCompare(y.cohort, "es"));
}
