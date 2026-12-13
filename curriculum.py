"""2022 개정 교육과정 고등학교 통합과학 1·2 단원 체계 정의 (1A~1Q, 2A~2P)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class UnitDef:
    subject: str
    major_unit: str
    sub_units: Tuple[str, ...]
    standards_summary: str


CURRICULUM: Tuple[UnitDef, ...] = (
    UnitDef(
        subject="통합과학1",
        major_unit="과학의 기초",
        sub_units=(
            "1A: 시간과 공간",
            "1B: 기본량과 단위",
            "1C: 측정과 측정 표준",
            "1D: 신호와 정보",
        ),
        standards_summary=(
            "1A: 시간·공간 규모와 측정 방법 / "
            "1B: 기본량·유도량과 단위 / "
            "1C: 측정과 어림·측정 표준 / "
            "1D: 아날로그·디지털 신호와 정보 변환"
        ),
    ),
    UnitDef(
        subject="통합과학1",
        major_unit="물질과 규칙성",
        sub_units=(
            "1E: 우주 초기에 생성된 원소",
            "1F: 별의 진화와 원소의 생성",
            "1G: 원소의 주기성",
            "1H: 화학 결합",
            "1I: 지각과 생명체를 구성하는 물질",
            "1J: 물질의 전기적 성질",
        ),
        standards_summary=(
            "1E: 빅뱅·스펙트럼·수소와 헬륨 생성 / "
            "1F: 별의 진화·핵융합·태양계 형성 / "
            "1G: 주기율표·원자가 전자·옥텟 규칙 / "
            "1H: 이온 결합·공유 결합과 물질의 성질 / "
            "1I: 규산염 광물·단백질·핵산(DNA/RNA) / "
            "1J: 도체·절연체·반도체·초전도체"
        ),
    ),
    UnitDef(
        subject="통합과학1",
        major_unit="시스템과 상호작용",
        sub_units=(
            "1K: 지구시스템의 구성과 상호작용",
            "1L: 지권의 변화와 판 구조론",
            "1M: 중력과 역학 시스템",
            "1N: 충돌과 역학 시스템",
            "1O: 생명 시스템에서의 화학 반응",
            "1P: 세포막을 통한 물질의 출입",
            "1Q: 세포 내 정보의 흐름",
        ),
        standards_summary=(
            "1K: 지구시스템 권역·물질 순환·에너지 흐름 / "
            "1L: 판의 경계·지진·화산 활동 / "
            "1M: 자유낙하·수평 던진 운동·중력 / "
            "1N: 관성·운동량·충격량과 안전장치 / "
            "1O: 효소·활성화 에너지·물질대사 / "
            "1P: 선택적 투과성·확산·삼투 / "
            "1Q: 유전자·전사·번역·단백질 합성"
        ),
    ),
    UnitDef(
        subject="통합과학2",
        major_unit="변화와 다양성",
        sub_units=(
            "2A: 지질 시대의 환경과 생물",
            "2B: 생물의 진화",
            "2C: 생물다양성과 보전",
            "2D: 산화와 환원",
            "2E: 산과 염기",
            "2F: 에너지의 흡수와 방출",
        ),
        standards_summary=(
            "2A: 화석·지질 시대 환경 변화와 대멸종 / "
            "2B: 변이·자연선택과 진화 / "
            "2C: 유전적·종·생태계 다양성과 보전 / "
            "2D: 산화·환원 반응과 화학량론(차반량계수 등) / "
            "2E: 산·염기 성질과 중화 반응 / "
            "2F: 발열 반응·흡열 반응과 이용"
        ),
    ),
    UnitDef(
        subject="통합과학2",
        major_unit="환경과 에너지",
        sub_units=(
            "2G: 생물과 환경",
            "2H: 생태계평형",
            "2I: 지구 환경 변화",
            "2J: 태양 에너지",
            "2K: 전기 에너지",
            "2L: 에너지 효율",
        ),
        standards_summary=(
            "2G: 생태계 구성요소·비생물적 요인과 생물 상호관계 / "
            "2H: 먹이 그물·생태 피라미드·생태계 평형 / "
            "2I: 온실효과·지구온난화·엘니뇨·사막화 / "
            "2J: 태양 수소 핵융합·질량 결손·에너지 전환 / "
            "2K: 전자기 유도·발전기·화력·핵발전 / "
            "2L: 열효율·신재생 에너지·지속가능 발전"
        ),
    ),
    UnitDef(
        subject="통합과학2",
        major_unit="과학과 미래 사회",
        sub_units=(
            "2M: 과학의 유용성과 필요성",
            "2N: 빅데이터의 활용",
            "2O: 과학기술의 발전과 한계",
            "2P: 사회적 쟁점과 과학 윤리",
        ),
        standards_summary=(
            "2M: 감염병 진단·추적과 과학의 필요성 / "
            "2N: 빅데이터 활용 사례·장단점 / "
            "2O: AI·로봇·IoT 활용과 한계 / "
            "2P: 과학 관련 사회적 쟁점(SSI)과 과학 윤리"
        ),
    ),
    UnitDef(
        subject="기타/미분류",
        major_unit="기타/미분류",
        sub_units=("기타/미분류",),
        standards_summary="단순 강의·교재 문의, 학습 상담, 교육과정 외 질문",
    ),
)

SUBJECTS: Tuple[str, ...] = ("통합과학1", "통합과학2", "기타/미분류")

QUESTION_TYPES: Tuple[str, ...] = (
    "개념 이해",
    "오개념/혼동",
    "자료/그래프 해석",
    "문제 풀이",
    "단순 강의·교재 문의/기타",
)

SUB_TO_MAJOR: Dict[str, Tuple[str, str]] = {
    sub: (u.subject, u.major_unit)
    for u in CURRICULUM
    for sub in u.sub_units
}


def all_major_units() -> List[str]:
    return [u.major_unit for u in CURRICULUM]


def all_sub_units() -> List[str]:
    return [sub for u in CURRICULUM for sub in u.sub_units]


def curriculum_order_payload() -> List[Dict[str, object]]:
    return [
        {
            "subject": u.subject,
            "major_unit": u.major_unit,
            "sub_units": list(u.sub_units),
        }
        for u in CURRICULUM
    ]


def curriculum_prompt_text() -> str:
    lines: List[str] = []
    for u in CURRICULUM:
        subs = ", ".join(u.sub_units)
        lines.append(f"- [{u.subject}] {u.major_unit}: {subs}")
        lines.append(f"  핵심 내용: {u.standards_summary}")
    return "\n".join(lines)
