# Conectar o Google Agenda e os Contatos

O Jarvis consegue **ler** a sua agenda ("o que eu tenho amanhã?") e **procurar contatos**
("qual o telefone da Maria?"). Ele **não cria, não muda e não apaga** nada no Google.

Para isso, você cria uma vez um "app" grátis no Google Cloud e autoriza o Jarvis a ler a
sua conta. Leva uns 10 minutos.

## 1. Escolha o projeto

1. Abra <https://console.cloud.google.com> e entre com a sua conta Google.
2. No topo da página, clique no seletor de projeto. Use o mesmo projeto da chave do Gemini
   ou clique em **Novo projeto** (nome sugerido: `meu-jarvis`).

## 2. Ative as duas APIs

1. Menu ☰ > **APIs e serviços** > **Biblioteca**.
2. Pesquise **Google Calendar API**, abra e clique em **Ativar**.
3. Volte, pesquise **People API**, abra e clique em **Ativar**.

## 3. Configure a tela de autorização

1. Menu ☰ > **APIs e serviços** > **Tela de permissão OAuth** (ou **Google Auth Platform**).
2. Clique em **Começar** e preencha:
   - **Nome do app:** `Meu Jarvis`
   - **E-mail de suporte:** o seu e-mail
   - **Público:** **Externo**
   - **Dados de contato:** o seu e-mail
3. Conclua.
4. Em **Público** (ou **Usuários de teste**), clique em **Adicionar usuários** e coloque o
   **seu próprio Gmail**.

> **Importante: o app em "Teste" desconecta a cada 7 dias.** Enquanto o app está em modo
> de teste, o Google corta a autorização depois de 7 dias, e você precisa rodar o comando
> do passo 5 de novo. Para não acontecer isso, na página **Público** clique em
> **Publicar app** e confirme. Como o app é só seu, você não precisa enviar nada para o
> Google analisar. Na hora de autorizar vai aparecer o aviso "O Google não verificou este
> app", e basta continuar (passo 6).

## 4. Crie o cliente e baixe o arquivo

1. Menu ☰ > **APIs e serviços** > **Credenciais** (ou **Google Auth Platform** > **Clientes**).
2. **Criar credenciais** > **ID do cliente OAuth**.
3. **Tipo de aplicativo:** **App para computador** (Desktop app). Nome: `Jarvis`.
4. Clique em **Criar** e depois em **Baixar JSON**. O arquivo vai para a pasta Downloads
   com um nome parecido com `client_secret_123...apps.googleusercontent.com.json`.

> Esse arquivo é uma credencial: não compartilhe nem coloque no GitHub.

## 5. Conecte o Jarvis

Abra o **PowerShell** e rode o comando abaixo, trocando o caminho pelo do arquivo baixado.
Dica: arraste o arquivo para dentro do PowerShell que ele cola o caminho.

```powershell
& "A:\SKILLS INSTALADAS CLAUDE\meu-assistente\.venv\Scripts\jarvis.exe" --conectar-google "C:\Users\SEU_USUARIO\Downloads\client_secret_XXXX.json"
```

O Jarvis guarda uma cópia do arquivo na pasta de configurações dele. Assim, das próximas
vezes basta rodar só `--conectar-google`, sem o caminho.

## 6. Autorize no navegador

1. O navegador abre a tela de login do Google. Escolha a sua conta.
2. Se aparecer **"O Google não verificou este app"**, clique em **Avançado** e depois em
   **Acessar Meu Jarvis (não seguro)**. O aviso aparece porque o app é seu e não passou
   pela análise do Google.
3. Marque as duas permissões (**ver a agenda** e **ver os contatos**) e clique em **Continuar**.
4. Quando aparecer "Pronto! Pode fechar esta aba", feche a aba. No PowerShell aparece
   **"Conta Google conectada"**.

## 7. Ligue as permissões no Jarvis

Abra o Jarvis, clique na **engrenagem**, vá na aba **Permissões** e ligue **Google Agenda**
e **Contatos do Google**. Depois experimente:

- "Jarvis, o que eu tenho amanhã?"
- "Tenho alguma coisa na sexta?"
- "Qual o telefone da Maria?"
- "Manda no WhatsApp da Maria que eu chego às 8." (se o WhatsApp não achar pelo nome, ele
  procura o número nos contatos)

## Desconectar

```powershell
& "A:\SKILLS INSTALADAS CLAUDE\meu-assistente\.venv\Scripts\jarvis.exe" --desconectar-google
```

Para cortar o acesso de vez: <https://myaccount.google.com/connections> > **Meu Jarvis** >
**Excluir todas as conexões**.

## Se algo der errado

| O Jarvis diz | O que fazer |
|---|---|
| "A conta Google ainda não está conectada" | Faça os passos 5 e 6. |
| "A autorização do Google expirou ou foi cortada" | Rode `--conectar-google` de novo. Se acontece toda semana, publique o app (aviso do passo 3). |
| "A API do Google não está ativada" | Faça o passo 2 no **mesmo projeto** do arquivo baixado. |
| Erro `access_denied` no navegador | Faltou colocar o seu Gmail como usuário de teste (passo 3.4) ou publicar o app. |
