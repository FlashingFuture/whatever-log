// 공용 컴포넌트(components/common)의 모습들.

import {
  createButton,
  createButtonGroup,
} from "../../components/common/Button";
import { createConfirmScene } from "../../components/common/ConfirmScene";
import { createDashboard } from "../../components/common/Dashboard";
import { createIcon, type IconName } from "../../components/common/Icon";
import { createIconButton } from "../../components/common/IconButton";
import {
  createMenuPanel,
  type MenuGroup,
} from "../../components/common/MenuPanel";
import { createModal } from "../../components/common/Modal";
import { createNoticeList } from "../../components/common/NoticeList";
import { togglePopover } from "../../components/common/Popover";
import { createProgressBar } from "../../components/common/ProgressBar";
import { createSegmentedControl } from "../../components/common/SegmentedControl";
import { createStatusView } from "../../components/common/StatusView";
import { createStepper } from "../../components/common/Stepper";
import { showToast } from "../../components/common/Toast";
import { createTripleNav } from "../../components/common/TripleNav";
import { noop } from "../fixtures";
import { row, sized, text } from "../parts";
import type { CatalogEntry } from "../types";

const ICONS: IconName[] = [
  "plus",
  "pencil",
  "trash",
  "close",
  "play",
  "back",
  "menu",
];

/** 앱 틀이 메뉴에 넣는 보고서 묶음(로그인과 상관없이 늘 있다). */
const REPORT_GROUP: MenuGroup = {
  title: "보고서",
  items: [
    {
      kind: "link",
      label: "보고서",
      route: { name: "report", day: null },
    },
  ],
};

export const COMMON: CatalogEntry[] = [
  {
    id: "button",
    title: "단추 (Button)",
    states: [
      {
        name: "기본·눌림·못 누름",
        render: () =>
          row(
            createButton({ label: "저장", onClick: noop }),
            createButton({ label: "켜짐", onClick: noop, pressed: true }),
            createButton({ label: "못 누름", onClick: noop, disabled: true }),
          ),
      },
      {
        name: "모양(variant)",
        render: () =>
          row(
            createButton({ label: "보조", onClick: noop }),
            createButton({ label: "저장", onClick: noop, variant: "primary" }),
            createButton({
              label: "저장 중…",
              onClick: noop,
              variant: "primary",
              disabled: true,
            }),
            createButton({ label: "삭제", onClick: noop, variant: "danger" }),
            createButton({
              label: "목표 프로세스 관리",
              onClick: noop,
              variant: "link",
            }),
          ),
      },
      {
        name: "묶음",
        render: () =>
          createButtonGroup(
            [
              createButton({ label: "일", onClick: noop, pressed: true }),
              createButton({ label: "주", onClick: noop }),
              createButton({ label: "월", onClick: noop }),
            ],
            "구간 단위",
          ),
      },
    ],
  },
  {
    id: "icon-button",
    title: "아이콘 단추 (IconButton, Icon)",
    states: [
      {
        name: "아이콘 전부",
        render: () => row(...ICONS.map((name) => createIcon(name))),
      },
      {
        name: "기본·위험",
        render: () =>
          row(
            createIconButton({
              icon: "pencil",
              label: "고치기",
              onClick: noop,
            }),
            createIconButton({
              icon: "trash",
              label: "지우기",
              onClick: noop,
              tone: "danger",
            }),
          ),
      },
    ],
  },
  {
    id: "segmented-control",
    title: "고르기 (SegmentedControl)",
    states: [
      {
        name: "기본",
        render: () =>
          createSegmentedControl({
            options: [
              { value: "day", label: "일" },
              { value: "week", label: "주" },
              { value: "month", label: "월" },
            ],
            selected: "week",
            onChange: noop,
            ariaLabel: "구간 단위",
          }),
      },
    ],
  },
  {
    id: "stepper",
    title: "이전·다음 (Stepper)",
    states: [
      {
        name: "양쪽 가능",
        render: () =>
          createStepper({
            label: "2026년 12월 8일 (화)",
            hint: "오늘",
            canGoPrev: true,
            canGoNext: true,
            onPrev: noop,
            onNext: noop,
          }),
      },
      {
        name: "다음 없음",
        render: () =>
          createStepper({
            label: "2026년 12월",
            canGoPrev: true,
            canGoNext: false,
            onPrev: noop,
            onNext: noop,
            onLabelClick: noop,
          }),
      },
    ],
  },
  {
    id: "triple-nav",
    title: "세 칸 이동 (TripleNav)",
    states: [
      {
        name: "테두리",
        render: () =>
          createTripleNav({
            center: text("목표 전체"),
            bordered: true,
            onPrevious: noop,
            onNext: noop,
            state: {
              previous: {
                hint: "운동",
                ariaLabel: "이전 목표: 운동",
                title: "운동",
                disabled: false,
              },
              next: {
                hint: null,
                ariaLabel: "다음 목표",
                title: "",
                disabled: true,
              },
            },
          }).element,
      },
      {
        name: "테두리 없음",
        render: () =>
          createTripleNav({
            center: text("공부"),
            bordered: false,
            onPrevious: noop,
            onNext: noop,
            state: {
              previous: {
                hint: null,
                ariaLabel: "이전",
                title: "",
                disabled: false,
              },
              next: {
                hint: null,
                ariaLabel: "다음",
                title: "",
                disabled: false,
              },
            },
          }).element,
      },
    ],
  },
  {
    id: "status-view",
    title: "상태 조각 (StatusView)",
    states: [
      {
        name: "불러오는 중",
        render: () => createStatusView({ state: "loading" }),
      },
      {
        name: "비어 있음",
        render: () =>
          createStatusView({
            state: "empty",
            text: "아직 목표가 없어요. 목표를 만들고 프로세스를 연결해 보세요.",
            action: { label: "목표 만들기", onClick: noop },
          }),
      },
      {
        name: "오류",
        render: () =>
          createStatusView({
            state: "error",
            message: "hub에 닿지 못했어요.",
            onRetry: noop,
          }),
      },
    ],
  },
  {
    id: "confirm-scene",
    title: '확인 장면 — 모달의 "정말 할까요" (ConfirmScene)',
    states: [
      {
        name: "지우기(되돌릴 수 없음)",
        render: () =>
          sized(
            "420px",
            createConfirmScene({
              question: "이 알림을 삭제하시겠습니까?",
              detail: "평일 21:00 · 오늘 목표의 80%에 못 미치면",
              onConfirm: () => Promise.resolve(),
              onDone: noop,
              onCancel: noop,
            }),
          ),
      },
      {
        name: "옮기기(되돌릴 수 있음)",
        render: () =>
          sized(
            "420px",
            createConfirmScene({
              question:
                "그사이 다른 목표의 보고서를 신청했어요. 이 목표로 옮길까요?",
              detail:
                "보고서는 한 목표만 받을 수 있어요. 옮기면 그 목표의 보고서는 더 오지 않아요.",
              confirmLabel: "옮기기",
              danger: false,
              onConfirm: () => Promise.resolve(),
              onDone: noop,
              onCancel: noop,
            }),
          ),
      },
    ],
  },
  {
    id: "menu-panel",
    title: "햄버거 메뉴의 내용 (MenuPanel)",
    states: [
      {
        name: "로그인 전",
        render: () =>
          createMenuPanel([
            {
              title: "계정",
              items: [{ kind: "action", label: "로그인", onSelect: noop }],
            },
            // 로그인 전에는 목표 동기화가 없어 목표 묶음이 빠진다.
            { title: "목표", items: [] },
            REPORT_GROUP,
          ]),
      },
      {
        name: "로그인 후 · 보고서 화면에서",
        render: () =>
          createMenuPanel([
            {
              title: "계정",
              items: [
                { kind: "note", text: "me@example.com" },
                { kind: "action", label: "로그아웃", onSelect: noop },
                {
                  kind: "action",
                  label: "계정 삭제",
                  tone: "danger",
                  onSelect: noop,
                },
              ],
            },
            {
              title: "목표",
              items: [{ kind: "action", label: "목표 동기화", onSelect: noop }],
            },
            {
              title: "보고서",
              items: [
                {
                  kind: "link",
                  label: "보고서",
                  route: { name: "report", day: null },
                  current: true,
                },
              ],
            },
          ]),
      },
    ],
  },
  {
    id: "progress-bar",
    title: "달성률 막대 (ProgressBar)",
    states: [
      {
        name: "0% · 50% · 100%에서 멈춤(130%)",
        render: () => {
          // 막대는 자리의 폭을 채운다 — 한 줄(row)에 두면 폭이 0이 되어 세로로 쌓는다.
          const stack = document.createElement("div");
          stack.append(
            createProgressBar("빈 막대", 0),
            createProgressBar("절반", 50),
            createProgressBar("넘침", 130),
          );
          return sized("16rem", stack);
        },
      },
    ],
  },
  {
    id: "notice-list",
    title: "손볼 것 (NoticeList)",
    states: [
      {
        name: "에이전트 멈춤 · 동기화 오류",
        render: () =>
          sized(
            "22rem",
            createNoticeList([
              {
                title: "알림 에이전트가 멈췄어요",
                detail:
                  "알림 에이전트가 멈춰 있어 지금은 알림이 가지 않아요. 시작 메뉴의 whatever.log로 다시 시작할 수 있어요.",
              },
              {
                title: "동기화 오류",
                detail:
                  "서버에 닿지 못했어요. 인터넷 연결을 확인해 주세요. 마지막으로 동기화된 때: 2시간 전.",
              },
            ]),
          ),
      },
    ],
  },
  {
    id: "dashboard",
    title: "두 칸 배치 (Dashboard)",
    states: [
      {
        name: "옆·본문",
        render: () =>
          createDashboard([text("옆 칸(요약)")], [text("본문 칸(차트)")]),
      },
    ],
  },
  {
    id: "overlays",
    title: "모달·팝업·토스트 (Modal, Popover, Toast)",
    interactive: true,
    states: [
      {
        name: "눌러서 연다",
        render: () => {
          const modal = createModal({ label: "보기 모달", onClose: noop });
          const openModal = createButton({
            label: "모달 열기",
            onClick: () => {
              modal.show({
                title: "목표 관리",
                content: text("모달 본문이 여기 들어가요."),
                actions: [
                  createIconButton({
                    icon: "plus",
                    label: "목표 추가",
                    onClick: noop,
                  }),
                ],
              });
              modal.open();
            },
          });
          openModal.dataset.catalog = "open-modal";
          const popoverContent = text("팝업 내용이에요.");
          const openPopover = createButton({
            label: "팝업 열기",
            onClick: (button) =>
              togglePopover(button, popoverContent, "보기 팝업"),
          });
          openPopover.dataset.catalog = "open-popover";
          const toast = createButton({
            label: "토스트 띄우기",
            onClick: () => showToast("Code.exe 실행을 요청했어요."),
          });
          toast.dataset.catalog = "show-toast";
          return row(openModal, openPopover, toast);
        },
      },
    ],
  },
];
