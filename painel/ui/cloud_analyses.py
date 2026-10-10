"""Resultados da IA lidos da nuvem, sem converter segmentação em alturas fictícias."""
import pandas as pd
import streamlit as st
from ui.components import table, csv_bytes


def render(page,client,records,backend,token):
    st.subheader('Análises de segmentação no Firebase')
    frame=pd.DataFrame(records)
    frame['timestamp']=pd.to_datetime(frame.timestamp,utc=True)
    frame['Água (%)']=frame.water_fraction*100
    a,b,c=st.columns(3)
    a.metric('Análises registradas',len(frame))
    b.metric('Inferência da última análise',f"{frame.iloc[0].inference_ms:.0f} ms")
    c.metric('Nível da água','Aguardando calibração')
    st.caption('Horários de processamento das imagens de teste. A porcentagem de água é uma saída da segmentação, não uma altura em centímetros.')
    if page=='Home':
        latest=frame.iloc[0]
        st.caption('Última análise: '+latest.source_name)
        for col,kind,label in zip(st.columns(3),['image_base64','mask_base64','overlay_base64'],['Imagem analisada','Segmentação do modelo','Sobreposição']):
            with col:
                try:
                    st.image(client.analysis_image(latest.id,kind),caption=label,width='stretch')
                except OSError:
                    st.warning('Imagem não disponível neste servidor.')
        for col,(_,row) in zip(st.columns(3),frame.iloc[1:4].iterrows()):
            with col:
                try:
                    st.image(client.analysis_image(row.id),caption=row.source_name,width='stretch')
                except OSError:
                    st.caption(row.source_name+' · imagem local indisponível')
    elif page=='Dashboard':
        st.bar_chart(frame.set_index('source_name')[['Água (%)']])
        display=frame[['timestamp','source_name','Água (%)','inference_ms','calibrated','model_sha256']]
        table(display)
        st.download_button('Exportar análises (CSV)',csv_bytes(display),'analises_ia.csv','text/csv')
    elif page=='Logs':
        processing,access,alerts=st.tabs(['Análises da IA','Acessos ao painel','Alertas'])
        with processing:
            table(frame[['timestamp','source_name','inference_ms','calibrated','reason']])
        with access:
            table(backend.logs(token,'acessos'))
        with alerts:
            st.info('As análises sem calibração física não geram alertas de nível.')
