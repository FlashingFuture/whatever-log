import type { ProcessUsage } from "../../api";
import { formatDuration, truncateName } from "../../lib/format";
import { createRouteLink, type Route } from "../../router/router";
import { createLaunchButton } from "./LaunchButton";
import styles from "./ProcessColumn.module.css";
import { createProcessIcon } from "./ProcessIcon";
import { createUsageBar } from "./UsageBar";

// 열이 좁아서 긴 이름은 이 글자 수에서 "…"로 줄인다(전체 이름은 title/aria-label로).
const NAME_MAX_CHARS = 10;

export interface UsageColumnProps {
  /** 칸 아래에 보이는 이름(긴 이름은 줄여서). */
  name: string;
  /** 스크린 리더·툴팁에 쓰는 전체 이름. */
  fullName: string;
  usage: Pick<
    ProcessUsage,
    "active_seconds" | "idle_seconds" | "background_seconds" | "total_seconds"
  >;
  icon: Node;
  /** 아이콘 오른쪽 아래에 작게 겹쳐 붙이는 표시(사이트 칸의 브라우저 아이콘). */
  badge?: Node;
  /** 누르면 가는 곳. */
  route: Route;
  /** 칸에 마우스를 올리거나 포커스가 있을 때 나타나는 ▶(실행·사이트 열기 단추 — `LaunchButton`의 compact). 없으면 단추를 두지 않는다. */
  action?: HTMLElement;
}

/** 차트 칸의 실행 ▶. 같은 프로세스가 알림 카드에도 나올 수 있어 포커스 키에 자리(column)를 붙인다. */
export function columnLaunch(process: string): HTMLElement {
  return createLaunchButton(process, {
    compact: true,
    focusKey: `launch-column-${process}`,
  });
}

/** 실행할 수 있는 이름이 없을 때의 기본값(단추 없음). */
const NOTHING_LAUNCHABLE: ReadonlySet<string> = new Set();

/**
 * 차트의 칸 하나: 세로 막대(높이 = 전체 시간, 안쪽은 활성/유휴/백그라운드가 아래서부터 쌓임) + 아이콘 + 이름 + 활성/전체 시간.
 * 프로세스 칸과 사이트 칸(목표 화면)이 같이 쓴다 — 칸이 무엇을 나타내는지는 이름·아이콘·이동 경로로만 받는다.
 * 단추(`action`)를 주면 칸을 틀로 감싸 링크 옆(오른쪽 위에 겹쳐)에 ▶를 둔다 — 링크 안에는 단추를 넣을 수 없다.
 */
export function createUsageColumn(
  props: UsageColumnProps,
  maxTotal: number,
): HTMLElement {
  const { usage: row } = props;
  const link = createRouteLink(props.route);
  link.className = styles.column;

  const shownName = truncateName(props.name, NAME_MAX_CHARS);
  const activeText = formatDuration(row.active_seconds);
  const totalText = `총 ${formatDuration(row.total_seconds)}`;
  const parts =
    `활성 ${activeText}, ` +
    `유휴 ${formatDuration(row.idle_seconds)}, ` +
    `백그라운드 ${formatDuration(row.background_seconds)}`;
  // 막대는 색으로만 구분되므로 수치를 텍스트로도 준다(링크의 이름이 된다). 이름은 칸에 보이는 글(이름·활성·총)로 시작한다 —
  // 음성 입력은 보이는 글을 말해 누르기 때문이다. 줄인 이름이면 전체 이름을 덧붙인다.
  const fullName = shownName === props.fullName ? "" : ` (${props.fullName})`;
  link.setAttribute(
    "aria-label",
    `${shownName} ${activeText} ${totalText}${fullName} — ${parts}`,
  );
  link.title = `${props.fullName}: ${parts}, ${totalText}`;

  const track = createUsageBar(row, maxTotal);
  track.classList.add(styles.bar);

  const name = document.createElement("span");
  name.className = styles.name;
  // 프로세스 이름은 OS에서 온 값이라 textContent로만 넣는다.
  name.textContent = shownName;

  const active = document.createElement("span");
  active.className = styles.active;
  active.textContent = activeText;
  const total = document.createElement("span");
  total.className = styles.total;
  total.textContent = totalText;

  const icon = document.createElement("span");
  icon.className = styles.iconWrap;
  icon.append(props.icon);
  if (props.badge) {
    const badge = document.createElement("span");
    badge.className = styles.badge;
    badge.append(props.badge);
    icon.append(badge);
  }

  // 칸 사이의 공백은 flex 배치라 그려지지 않지만, 글로 읽을 때 "Code.exe 1시간 0분"처럼 낱말이 붙지 않게 한다
  // (보이는 글이 링크 이름에 들어 있는지 재는 접근성 검사도 이 글을 본다).
  link.append(track, icon, name, " ", active, " ", total);
  if (props.action === undefined) {
    return link;
  }
  const cell = document.createElement("div");
  cell.className = styles.cell;
  props.action.classList.add(styles.cellLaunch);
  cell.append(link, props.action);
  return cell;
}

/** 홈 차트의 프로세스 한 칸. 누르면 그 프로세스의 상세로 가고, 실행할 수 있는 프로세스면 ▶로 바로 띄운다. */
export function createProcessColumn(
  row: ProcessUsage,
  maxTotal: number,
  launchable: ReadonlySet<string> = NOTHING_LAUNCHABLE,
): HTMLElement {
  return createUsageColumn(
    {
      name: row.process,
      fullName: row.process,
      usage: row,
      icon: createProcessIcon(row.process),
      route: { name: "process", process: row.process },
      action: launchable.has(row.process)
        ? columnLaunch(row.process)
        : undefined,
    },
    maxTotal,
  );
}
