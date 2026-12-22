import type { GoalTarget } from "../../lib/goalOverview";
import { createSiteOpenButton } from "./LaunchButton";
import { columnLaunch, createUsageColumn } from "./ProcessColumn";
import { createProcessIcon, createSiteIcon } from "./ProcessIcon";

/**
 * 목표에 연결한 대상(프로세스 또는 사이트) 하나의 차트 칸. 사이트는 사이트 아이콘에 그 사이트를 연 브라우저 아이콘을 작게 겹쳐 붙이고, 누르면 그 브라우저의 상세로 간다.
 * 목표 화면에서 목표 하나를 볼 때의 칸이다. 프로세스 칸은 실행할 수 있으면 ▶로 바로 띄우고, 사이트 칸은 그 브라우저가 실행할 수 있으면 ▶로 그 사이트를 연다.
 */
export function createGoalTargetColumn(
  target: GoalTarget,
  maxTotal: number,
  launchable: ReadonlySet<string> = new Set(),
): HTMLElement {
  if (target.kind === "process") {
    return createUsageColumn(
      {
        name: target.process,
        fullName: target.process,
        usage: target.usage,
        icon: createProcessIcon(target.process),
        route: { name: "process", process: target.process },
        action: launchable.has(target.process)
          ? columnLaunch(target.process)
          : undefined,
      },
      maxTotal,
    );
  }
  return createUsageColumn(
    {
      name: target.domain,
      fullName: `${target.domain} (${target.browser})`,
      usage: target.usage,
      icon: createSiteIcon(target.domain),
      badge: createProcessIcon(target.browser),
      route: { name: "process", process: target.browser },
      action: launchable.has(target.browser)
        ? createSiteOpenButton(target.browser, target.domain, {
            compact: true,
            focusKey: `open-site-${target.browser}/${target.domain}`,
          })
        : undefined,
    },
    maxTotal,
  );
}
