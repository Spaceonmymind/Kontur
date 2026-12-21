import type { Content } from 'pdfmake/interfaces'
import { metric } from './metrics'
export type Book = {
  title?:string
  name: string
  date: string
  notice: string
  sections: { title: string; lines: string[]; table?: string[][]; urls: string[] }[]
  bars: { label: string; value: number }[]
}
function graph(book: Book) {
  const canvas = document.createElement('canvas')
  canvas.width = 1200
  canvas.height = 340
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = '#f3f5f8'
  ctx.fillRect(0, 0, 1200, 340)
  ctx.fillStyle = '#172435'
  ctx.font = 'bold 30px Arial'
  ctx.fillText('NPV по сценариям, ₽', 30, 46)
  const low = Math.min(0, ...book.bars.map((b) => b.value))
  const scale = 490 / Math.max(1, Math.max(0, ...book.bars.map((b) => b.value)) - low)
  const zero = 340 - low * scale
  ctx.fillStyle = '#8391a0'
  ctx.fillRect(zero, 70, 2, 250)
  book.bars.forEach(({ label, value }, i) => {
    const y = 114 + i * 84
    ctx.font = '26px Arial'
    ctx.fillStyle = '#162435'
    ctx.fillText(label, 30, y)
    ctx.fillText(metric('NPV', value), 855, y, 335)
    ctx.fillStyle = value < 0 ? '#b74432' : '#18776f'
    ctx.fillRect(zero, y - 24, value * scale, 30)
  })
  return canvas.toDataURL()
}
export async function downloadBook(book: Book, kind: 'PDF' | 'DOCX' | 'TXT') {
  const current=book.title?.startsWith('IFTP-2.2')
  const chartAt=current ? book.sections.findIndex(s=>s.title==='Сценарии и инвестиционные показатели') : 5
  const title = book.title ?? 'Инвестиционный обзор'
  const separate = (index: number) => current ? [0,4,5,8,9,11,12,13].includes(index) : book.title?.startsWith("IFTP-2.") ? [0,4,6,8,9].includes(index) : book.title==="Инвестиционный отчёт" ? index===0 || book.sections[index].title.startsWith("Приложение · бюджет") : index === 0 || (index !== 1 && index !== 5 &&
    (index < 7 || book.sections[index].lines.join(' ').length > 500))
  const toc = book.sections.map((s, i) => String(i + 1).padStart(2,'0') + '   ' + s.title)
  if (kind === 'TXT') {
    const lines = [book.name, book.date, book.notice, ...book.sections.flatMap((section,i)=>[
      '', toc[i], ...section.lines, ...(section.table??[]).map(row=>row.join(' · ')), ...section.urls,
    ])]
    const link=document.createElement('a')
    link.href=URL.createObjectURL(new Blob([lines.join('\n')],{type:'text/plain;charset=utf-8'}))
    link.download='Kontur.txt'
    link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),30000)
    return
  }
  const chart = book.bars.length ? graph(book) : null
  if (kind === 'PDF') {
    const pdf = (await import('pdfmake/build/pdfmake')).default
    const fonts = (await import('pdfmake/build/vfs_fonts')).default
    pdf.addVirtualFileSystem(fonts)
    const content: Content[] = [
      { text: 'КОНТУР     /     ' + book.date, color: '#ac4b0d', bold: true, margin: [0, 50, 0, 65] },
      { text: book.name, fontSize: 27, bold: true },
      { text: title, fontSize: 18, margin: [0, 12, 0, 36] },
      ...toc,
      { text: book.notice, margin: [0, 60, 0, 0], italics: true },
    ]
    book.sections.forEach((s, i) => {
      content.push({
        text: toc[i],
        pageBreak: separate(i) ? 'before' : undefined,
        fontSize: 18,
        bold: true,
        color: '#175352',
        margin: [0, 20, 0, 12],
      })
      s.lines.filter(Boolean).forEach((l) => content.push({ text: l, fontSize:i===3?10:11, margin: [0, 3, 0, i===3?3:6] }))
      if (s.table)
        content.push({
          layout: 'lightHorizontalLines',
          fontSize: 9,
          table: {
            headerRows: 1,
            keepWithHeaderRows: i === 5 && !book.title ? s.table.length - 1 : 0,
            widths: i === 1 && s.table[0].length === 3 ? [85, '*', 85] : s.table[0].map(() => '*'),
            body: s.table.map(row => [...row]),
          },
        })
      s.urls.forEach((url) => content.push({ text: url, link: url, color: '#176860' }))
      if (i === chartAt && chart) content.push({ image: chart, width: 470, margin: [0, 18, 0, 0] })
    })
    await pdf
      .createPdf({
        content,
        pageMargins: [54, 50, 54, 55],
        defaultStyle: { fontSize: 11, lineHeight: 1.32, color: '#1b3043' },
        footer: (n) => ({
          text: 'КОНТУР     /     ' + book.date + '                                      ' + n,
          margin: [54, 12],
          fontSize: 9,
        }),
      })
      .download('Kontur.pdf')
    return
  }
  const {
    Document,
    PageBreak,
    Paragraph,
    TextRun,
    ImageRun,
    Table,
    TableRow,
    TableCell,
    WidthType,
    ExternalHyperlink,
    HeadingLevel,
    Packer,
    Footer,
    PageNumber,
  } = await import('docx')
  const line = (text: string) =>
    new Paragraph({ spacing: { after: 160 }, children: [new TextRun({ text, size: 22, color: '24374C' })] })
  const children: (InstanceType<typeof Paragraph> | InstanceType<typeof Table>)[] = [
    line('КОНТУР     /     ' + book.date),
    new Paragraph({ heading: HeadingLevel.TITLE, text: book.name }),
    new Paragraph({ heading: HeadingLevel.HEADING_1, text: title }),
    ...toc.map(line),
    line(book.notice),
  ]
  book.sections.forEach((s, i) => {
    if(separate(i))children.push(new Paragraph({children:[new PageBreak()]}))
    children.push(
      new Paragraph({
        heading: HeadingLevel.HEADING_1,
        keepNext: true,
        text: toc[i],
      }),
      ...s.lines.map(line),
    )
    if (s.table)
      children.push(
        new Table({
          width: { size: 100, type: WidthType.PERCENTAGE },
          rows: s.table.map(
            (row, j) =>
              new TableRow({
                tableHeader: !j,
                cantSplit: i === 5,
                children: row.map(
                  (text) =>
                    new TableCell({
                      shading: { fill: j ? 'F2F6F8' : '165854' },
                      margins: { top: 80, bottom: 80, left: 80, right: 80 },
                      children: [
                        new Paragraph({
                          children: [
                            new TextRun({ text, bold: !j, size: 18, color: j ? '17394C' : 'FFFFFF' }),
                          ],
                        }),
                      ],
                    }),
                ),
              }),
          ),
        }),
      )
    s.urls.forEach((link) =>
      children.push(
        new Paragraph({
          children: [
            new ExternalHyperlink({ link, children: [new TextRun({ text: link, style: 'Hyperlink' })] }),
          ],
        }),
      ),
    )
    if (i === chartAt && chart)
      children.push(
        new Paragraph({
          children: [new ImageRun({ type: 'png', data: chart, transformation: { width: 520, height: 147 } })],
        }),
      )
  })
  const file = await Packer.toBlob(
    new Document({
      styles: { default: { document: { run: { font: 'Arial' } } } },
      sections: [
        {
          children,
          footers: {
            default: new Footer({
              children: [
                new Paragraph({
                  children: [new TextRun({ children: ['КОНТУР     /     ', PageNumber.CURRENT] })],
                }),
              ],
            }),
          },
        },
      ],
    }),
  )
  const a = document.createElement('a')
  a.href = URL.createObjectURL(file)
  a.download = 'Kontur.docx'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
}
