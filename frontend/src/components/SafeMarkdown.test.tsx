import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SafeMarkdown } from './SafeMarkdown';

describe('안전한 Markdown', () => {
  it('강조·코드·GFM 표를 렌더링한다', () => {
    render(<SafeMarkdown content={'**안전한 답변**\n\n`python`\n\n| 단계 | 상태 |\n| --- | --- |\n| 테스트 | 통과 |'} />);
    expect(screen.getByText('안전한 답변').tagName).toBe('STRONG');
    expect(screen.getByText('python').tagName).toBe('CODE');
    expect(screen.getByRole('table')).toHaveTextContent('통과');
  });

  it('스크립트·이벤트 HTML·위험한 URL과 원격 이미지 로딩을 막는다', () => {
    const { container } = render(<SafeMarkdown content={'<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">\n\n[위험 링크](javascript:alert%281%29)\n\n[데이터](data:text/html,test)\n\n![미리보기](https://example.com/tracker.png)'} />);
    expect(container.querySelector('script,img,iframe,svg')).toBeNull();
    expect(container.querySelector('[onerror]')).toBeNull();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.getByText('[이미지: 미리보기]')).toBeInTheDocument();
  });

  it('HTTPS 링크는 새 탭과 opener·referrer 차단 속성을 갖는다', () => {
    render(<SafeMarkdown content={'[문서](https://example.com/docs)'} />);
    expect(screen.getByRole('link', { name: '문서' })).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.getByRole('link')).toHaveAttribute('target', '_blank');
  });
});


it('실제 줄바꿈은 제목과 목록으로 표시하고 코드의 역슬래시와 내부 식별자는 보존한다', () => {
 render(<SafeMarkdown content={'## 검토 보고\n\n- 확인된 근거\n\n```text\nagent_id=gongjo; literal=\\n\n```'} />);
 expect(screen.getByRole('heading',{name:'검토 보고'})).toHaveProperty('tagName','H2');
 expect(screen.getByRole('listitem')).toHaveTextContent('확인된 근거');
 expect(screen.getByText(/agent_id=gongjo/).tagName).toBe('CODE');
 expect(screen.getByText(/agent_id=gongjo/)).toHaveTextContent(String.raw`literal=\n`);
});
