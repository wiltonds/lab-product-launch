-- Ideias digitadas: o funil guarda qual ideia a pessoa escolheu e o texto que ela escreveu (até 80 letras).
-- Serve para a curadoria mensal: as ideias que mais pedem e ainda não estão no catálogo.
alter table public.eventos add column if not exists detalhe text check (char_length(detalhe) <= 80);
alter table public.eventos drop constraint if exists eventos_evento_check;
alter table public.eventos add constraint eventos_evento_check check (evento in
  ('abriu', 'comecou', 'resultado', 'abriu_plano', 'pediu_pdf', 'lead', 'teste_clientes', 'chamou_whatsapp', 'ideia_escolhida'));

-- Curadoria: o que as pessoas escrevem, do mais pedido ao menos (rodar no SQL Editor).
-- select atividade, detalhe, count(*) as vezes from public.eventos
--  where evento = 'ideia_escolhida' group by 1, 2 order by vezes desc limit 50;
