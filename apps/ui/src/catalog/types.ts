/** 모음 화면의 한 모습(같은 컴포넌트의 기본·비어 있음·오류 같은 상태 하나). */
export interface CatalogState {
  name: string;
  render: () => Node;
  /** 차트처럼 넓게 쓰는 것: 한 줄을 다 쓴다. */
  wide?: boolean;
}

/** 모음 화면의 한 항목: 컴포넌트 하나와 그 모습들. 화면 시험이 항목마다 스크린샷을 견준다. */
export interface CatalogEntry {
  /** 주소의 #과 스크린샷 파일 이름에 쓴다(영문 소문자·하이픈). */
  id: string;
  title: string;
  states: CatalogState[];
  /** 눌러서 여는 것(모달·팝업·토스트)이라 스크린샷을 화면 시험이 따로 찍는다. */
  interactive?: boolean;
}
