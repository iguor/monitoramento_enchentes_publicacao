"""Original da captura na Galeria: caminho no Storage, ver e baixar sob demanda, e download em lote (ADM)."""
import streamlit as st
from services.originais_lote import MAX_BYTES, MAX_ITENS, estimativa, nome_arquivo
from services.unidades import formatar_tamanho

SEM_BUCKET = ('Originais não configurados neste painel: o bucket do Storage não está nos Secrets '
              '(FIREBASE_STORAGE_BUCKET). A miniatura continua disponível.')
SEM_ORIGINAL = ('Esta captura não tem original no Storage. Isso acontece com capturas anteriores ao envio pela API '
                'na nuvem e com originais marcados como ausentes na Raspberry (apagados antes do envio).')
FALHA = 'Não foi possível baixar o original agora (Storage indisponível). Tente de novo.'
NOTA_UTC = ('A pasta usa a data em UTC: capturas das 21:00 às 23:59 (Brasília) ficam na pasta do dia seguinte.')


def caminho(client, item):
    """Item 2: caminho calculado no bucket, nota da data UTC e id com botão de copiar (st.code)."""
    calculado = client.original_path(item['id'], item['timestamp_ms'])
    st.write('**Caminho do original no Storage**')
    st.code(calculado, language=None)
    st.caption(NOTA_UTC)
    st.write('**Id da captura**')
    st.code(item['id'], language=None)
    return calculado


def ver_e_baixar(client, item, calculado=None):
    """Item 1: "Ver imagem original" baixa o JPEG só no clique (cache ORIGINAIS); depois dele, "Baixar original"
    entrega os mesmos bytes, sem novo download. Sem original ou sem bucket: mensagem, sem erro."""
    from services.firebase_client import OriginalAusente
    if getattr(client, 'originals_available', False) is not True:
        st.info(SEM_BUCKET)
        return
    name = item['id']
    abertos = st.session_state.setdefault('originais_abertos', set())
    if name not in abertos:
        vaga = st.empty()   # o botão some já na execução do clique
        if not vaga.button('Ver imagem original', key='galeria_original_'+name):
            st.caption('O original (1280 × 960) só é baixado do Storage ao clicar; depois, "Baixar original" aparece aqui.')
            return
        vaga.empty()
        abertos.add(name)
    try:
        conteudo = client.original(name)
    except OriginalAusente:
        st.info(SEM_ORIGINAL)
        return
    except PermissionError:
        raise
    except OSError:
        abertos.discard(name)
        st.warning(FALHA)
        return
    st.image(conteudo, caption='Imagem original (JPEG da Raspberry, guardado no Storage)', width='stretch')
    st.download_button('Baixar original', conteudo, nome_arquivo(client.device, name, item['timestamp_ms']),
                       'image/jpeg', key='galeria_baixar_'+name, on_click='ignore')
    st.caption(formatar_tamanho(len(conteudo)))
    gravado = client._object_from_url(client.original_url(name)) if calculado else None
    if gravado and gravado != calculado:
        st.warning('O caminho gravado pela API é diferente do calculado: ' + gravado)


def _plano(estado, itens):
    tamanhos = estado.get('tamanhos')
    return estimativa(itens, tamanhos, estado['inicio'])


OK_PREFIXO = 'originais_lote_ok_'   # uma caixa de confirmação por parte: cada parte começa desmarcada


def _limpar_confirmacoes():
    for chave in [k for k in st.session_state if str(k).startswith(OK_PREFIXO)]:
        del st.session_state[chave]


def _marcar_baixada(estado, numero):
    """Callback do botão de download: registra o clique (o navegador recebe o arquivo nesse clique)."""
    estado['baixada'] = numero


def lote(client, start_ms, end_ms, sufixo):
    """Download em lote (só ADM): estimativa pela listagem do bucket, partes planejadas antes e montadas uma por vez."""
    with st.expander('Baixar originais do período (ADM)'):
        if getattr(client, 'originals_available', False) is not True:
            st.info(SEM_BUCKET)
            return
        estado = st.session_state.setdefault('originais_lote', {})
        mascaras = st.checkbox('Incluir máscaras (PNG 256 × 256 de todas as classes, ~1,2 KB cada, pasta mascaras/ do ZIP)',
                               key='originais_lote_mascaras')
        assinatura = (client.device, start_ms, end_ms, mascaras)   # mudar a opção recomeça o lote
        if estado.get('assinatura') != assinatura:   # trocar o período descarta a lista e a parte montada
            estado.clear()
            estado['assinatura'] = assinatura
            _limpar_confirmacoes()
        st.caption(f'Os originais do período da Galeria vão em partes de até {MAX_ITENS} imagens e '
                   f'{formatar_tamanho(MAX_BYTES)}, montadas uma por vez só depois da confirmação. Cada ZIP leva um '
                   'manifesto.csv com o caminho usado e o SHA-256.')
        if 'itens' not in estado:
            if not st.button('Preparar download do período', key='originais_lote_preparar'):
                return
            itens = client.gallery_times(start_ms, end_ms)
            try:   # tamanhos reais: só nome e tamanho de cada objeto, sem baixar nenhum original
                tamanhos = client.original_sizes(start_ms, end_ms) if itens else {}
            except PermissionError:
                raise
            except OSError:
                tamanhos = None
            estado.update(itens=itens, tamanhos=tamanhos, inicio=0, parte=0, zip=None, baixada=0)
            st.rerun()   # o botão "Preparar" some já no clique
        st.caption('Período preparado. Use Recomeçar para refazer.')
        itens = estado['itens']
        if not itens:
            st.info('Nenhuma captura neste período.')
        else:
            _partes(client, estado, itens, sufixo, mascaras)
        if st.button('Recomeçar', key='originais_lote_recomecar'):
            estado.clear()
            _limpar_confirmacoes()
            st.rerun()


def _partes(client, estado, itens, sufixo, mascaras=False):
    e = _plano(estado, itens)
    if mascaras:
        st.caption(f"Com as máscaras, o lote usa {2*e['imagens']} operações de download do Storage (uma por original e "
                   f"uma por máscara: {2*e['cota_pct']:.1f}% da cota mensal sem custo). Capturas sem máscara (antes do "
                   'item 19 ou com falha no upload) aparecem como ausentes no manifesto.')
    if e['exata']:
        st.write(f"**{e['imagens']} imagens**, {formatar_tamanho(e['bytes'])} no total (tamanhos lidos do Storage), "
                 f"em {e['partes']} parte(s). Usa {e['cota_pct']:.1f}% da cota mensal sem custo de 50.000 downloads do Storage.")
        # Comparação dos ids da Galeria com a listagem já feita: nenhuma leitura a mais.
        if e['sem_original']:
            st.warning(f"{e['sem_original']} de {e['imagens']} captura(s) da Galeria não têm original no Storage "
                       '(pasta calculada) e aparecerão como ausentes no manifesto. A montagem ainda tenta a imagem_url '
                       'de cada uma; se ela apontar para outro objeto, o original entra como alternativa.')
        else:
            st.caption(f"Todas as {e['imagens']} capturas da Galeria têm original no Storage.")
    else:
        st.write(f"**{e['imagens']} imagens**, cerca de {formatar_tamanho(e['bytes'])} (estimativa pela média de campo de "
                 f"~300 KB por imagem; no máximo 1 MB cada), em cerca de {e['partes']} parte(s). "
                 f"Usa {e['cota_pct']:.1f}% da cota mensal sem custo de 50.000 downloads do Storage.")
        st.caption('Não foi possível ler os tamanhos no Storage agora: as partes são cortadas na montagem pelo limite de '
                   'tamanho, e as capturas sem original só aparecem no manifesto.')
    parte, atual = estado.get('zip'), estado['parte']
    if parte is not None:
        st.download_button(f"Baixar parte {atual} (ZIP, {formatar_tamanho(len(parte.conteudo))})", parte.conteudo,
                           f"originais_{client.device}_{sufixo}_parte{atual:02d}.zip", 'application/zip',
                           key='originais_lote_zip', on_click=_marcar_baixada, args=(estado, atual))
        st.caption(f"Parte {atual}: imagens {parte.inicio+1} a {parte.proximo} de {len(itens)} · "
                   f"{parte.contagem('incluído')} incluída(s), {parte.contagem('ausente')} ausente(s), "
                   f"{parte.contagem('erro')} com erro, {parte.alternativas} pela imagem_url (alternativa).")
    restantes = e['partes_restantes']
    if not restantes:
        st.success('Todas as partes do período foram montadas.')
        return
    comeco, fim = restantes[0]
    numero = atual + 1
    pendente = parte is not None and estado.get('baixada') != atual
    if parte is not None:
        st.info(f'Baixe a parte {atual} antes de montar a parte {numero}: ela será descartada da memória.')
    confirmado = st.checkbox(f'Confirmo o download dos originais da parte {numero} de {atual + len(restantes)} '
                             f'(imagens {comeco+1} a {fim} de {len(itens)})', key=OK_PREFIXO+str(numero))
    if pendente:
        st.caption(f'"Montar parte {numero}" é liberado depois do clique em "Baixar parte {atual}".')
    if st.button(f'Montar parte {numero}', key='originais_lote_montar', disabled=not confirmado or pendente):
        estado['zip'] = None   # libera a parte anterior antes de montar a próxima
        try:
            with st.spinner('Baixando os originais do Storage...'):
                nova = client.originais_parte(itens, comeco, mascaras=True) if mascaras else client.originais_parte(itens, comeco)
        except PermissionError:
            raise
        except (ConnectionError, OSError) as exc:
            st.warning(str(exc) or 'Não foi possível montar a parte agora.')
        else:
            estado.update(zip=nova, inicio=nova.proximo, parte=numero)
            _limpar_confirmacoes()
            st.rerun()   # redesenha com o botão de download da parte nova