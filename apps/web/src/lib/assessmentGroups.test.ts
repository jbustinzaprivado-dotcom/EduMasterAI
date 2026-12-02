import { describe, expect, it } from "vitest";
import { groupByOffering, type GroupableAssessment } from "./assessmentGroups";

const now = new Date("2026-12-02T12:00:00Z");
const a = (offering: string, course: string, due: string, extra: Partial<GroupableAssessment> = {}) =>
  ({ offering_id: offering, course_title: course, cohort: "2026-II", due_at: due, submissions: null, graded: null,
     mine: null, can_manage: false, ...extra });

describe("evaluaciones agrupadas por curso (D63)", () => {
  it("un grupo por oferta, en orden alfabético, y dentro por fecha límite", () => {
    const groups = groupByOffering([
      a("ml", "Machine Learning", "2026-12-20T00:00:00Z"),
      a("py", "Fundamentos de Python", "2026-12-15T00:00:00Z"),
      a("py", "Fundamentos de Python", "2026-12-05T00:00:00Z"),
    ], now);
    expect(groups.map((g) => g.offeringId)).toEqual(["py", "ml"]);
    expect(groups[0]!.items.map((i) => i.due_at)).toEqual(["2026-12-05T00:00:00Z", "2026-12-15T00:00:00Z"]);
  });

  it("cuenta las pendientes del estudiante: abiertas y sin entregar", () => {
    const [g] = groupByOffering([
      a("py", "Python", "2026-12-10T00:00:00Z", { mine: { attempts: 0, best_score: null } }), // pendiente
      a("py", "Python", "2026-11-10T00:00:00Z", { mine: { attempts: 0, best_score: null } }), // vencida
      a("py", "Python", "2026-12-12T00:00:00Z", { mine: { attempts: 1, best_score: null } }), // entregada
    ], now);
    expect(g!.pending).toBe(1);
  });

  it("cuenta las entregas por calificar solo donde el docente gestiona", () => {
    const [g] = groupByOffering([
      a("py", "Python", "2026-12-10T00:00:00Z", { can_manage: true, submissions: 5, graded: 2 }),
      a("py", "Python", "2026-12-11T00:00:00Z", { can_manage: true, submissions: 3, graded: 3 }),
      a("py", "Python", "2026-12-12T00:00:00Z", { can_manage: false, submissions: 4, graded: 0 }),
    ], now);
    expect(g!.toGrade).toBe(3);
  });
});
